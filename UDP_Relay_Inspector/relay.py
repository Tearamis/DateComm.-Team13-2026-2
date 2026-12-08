"""A UDP relay for actively testing an existing chat server."""
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass
import heapq
import math
import random
import selectors
import socket
import threading
import time

from protocol import decode_packet, ProtocolError


def resolve_seed(mode: str, value: str) -> int:
    if mode == '현재 컴퓨터 시간':
        return time.time_ns()
    try:
        return int(value)
    except ValueError as error:
        raise ValueError('직접 입력 시드는 정수여야 합니다.') from error


@dataclass(frozen=True)
class Impairments:
    loss: float = 0
    delay: float = 0
    jitter: float = 0
    duplicate: float = 0
    reorder: float = 0
    corrupt: float = 0
    seed: int = 17
    direction: str = '양방향'
    kind: str = '전체'

    def validate(self):
        if any(not 0 <= value <= 100 for value in (self.loss, self.duplicate, self.reorder, self.corrupt)):
            raise ValueError('손실·중복·순서 변경·손상 확률은 0~100%입니다.')
        if any(not 0 <= value <= 60000 for value in (self.delay, self.jitter)):
            raise ValueError('지연과 지터는 0~60000ms입니다.')


@dataclass(frozen=True)
class Decision:
    data: bytes
    delay: float = 0
    actions: tuple[str, ...] = ()
    drop: bool = False


@dataclass(frozen=True)
class PacketRecord:
    id: int
    timestamp: float
    upward: bool
    source: tuple[str, int]
    destination: tuple[str, int]
    before: bytes
    after: bytes | None
    actions: tuple[str, ...]
    elapsed_ms: float


class Relay:
    def __init__(self, listen, target, config, *, idle_timeout=60.0):
        self.idle_timeout = idle_timeout
        config.validate()
        self.config = config
        self.random = random.Random(config.seed)
        self.config_lock = threading.Lock()
        self.target = (socket.gethostbyname(target[0]), target[1])
        bind = socket.gethostbyname(listen[0])
        if self.target[1] == listen[1] and (self.target[0] == bind or bind == '0.0.0.0'):
            raise ValueError('수신 포트와 서버 포트를 서로 다르게 지정하세요.')
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.totals = Counter()
        self.buckets = OrderedDict()
        self.history = deque(maxlen=300)
        self.packets = deque(maxlen=500)
        self.next_packet_id = 0
        self.recent = OrderedDict()
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.bind((bind, listen[1]))
            self.socket.setblocking(False)
        except OSError:
            self.socket.close()
            raise
        self.address = self.socket.getsockname()
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def update_config(self, config):
        config.validate()
        with self.config_lock:
            if self.config.seed != config.seed:
                self.random.seed(config.seed)
            self.config = config
            self.record('settings_changed',
                        f'설정 적용 · 손실 {config.loss:g}% · 지연 {config.delay:g}ms · {config.direction} · {config.kind}')

    def close(self):
        self.stop_event.set()
        self.worker.join(timeout=1)

    def record(self, counter, detail=None):
        with self.lock:
            self.totals[counter] += 1
            second = math.floor(time.time())
            totals = self.buckets.setdefault(second, Counter())
            totals[counter] += 1
            if len(self.buckets) > 180:
                self.buckets.popitem(last=False)
            if detail:
                self.history.append((time.time(), detail))

    def snapshot(self, metric):
        with self.lock:
            end = int(time.time())
            start = max(next(iter(self.buckets), end), end-119)
            return (dict(self.totals), list(self.history),
                    [(sec, self.buckets.get(sec, {}).get(metric, 0)) for sec in range(start,end+1)])

    def packet_snapshot(self):
        with self.lock:
            return list(self.packets)

    def save_packet(self, observed, client, upward, raw, result, action=None):
        timestamp, started = observed
        source, destination = (client, self.target) if upward else (self.target, client)
        details = result.actions + ((action,) if action else ())
        with self.lock:
            self.next_packet_id += 1
            self.packets.append(PacketRecord(
                self.next_packet_id, timestamp, upward, source, destination, raw,
                None if result.drop or action else result.data, details,
                (time.monotonic() - started)*1000))

    def run(self):
        pending, connections = [], {}
        last_seen = {}
        next_expiry_check = 0.0
        order = 0
        with selectors.DefaultSelector() as selector:
            selector.register(self.socket, selectors.EVENT_READ, None)
            try:
                while not self.stop_event.is_set():
                    now = time.monotonic()
                    if now >= next_expiry_check:
                        next_expiry_check = now + min(1.0, self.idle_timeout)
                        expired = {client for client, seen in last_seen.items() if now - seen >= self.idle_timeout}
                        for client in expired:
                            upstream = connections.pop(client)
                            del last_seen[client]
                            selector.unregister(upstream)
                            upstream.close()
                            self.record('expired', f'{client[0]}:{client[1]} · 중계 연결 무응답 정리')
                        if expired:
                            pending = [item for item in pending if item[5] not in expired]
                            heapq.heapify(pending)
                            for key in [key for key in self.recent if key[0] in expired]:
                                del self.recent[key]
                    wait = min(.08, max(0, pending[0][0]-time.monotonic())) if pending else .08
                    for registered, _ in selector.select(wait):
                        incoming, client = registered.fileobj, registered.data
                        try:
                            raw, remote = incoming.recvfrom(65535)
                            if client is None:
                                client = remote
                                if client not in connections:
                                    if len(connections) >= 128:
                                        self.record('capacity', '클라이언트 세션 한도에 도달했습니다.')
                                        continue
                                    upstream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                                    try:
                                        upstream.setblocking(False)
                                        upstream.connect(self.target)
                                        selector.register(upstream, selectors.EVENT_READ, client)
                                    except OSError:
                                        upstream.close()
                                        raise
                                    connections[client] = upstream
                                last_seen[client] = time.monotonic()
                                send_socket, to, upward = connections[client], None, True
                            else:
                                send_socket, to, upward = self.socket, client, False
                            observed = (time.time(), time.monotonic())
                            for decision in self.apply(raw, client, upward):
                                if decision.drop:
                                    self.save_packet(observed, client, upward, raw, decision)
                                elif len(pending) >= 24000:
                                    self.record('capacity', '지연 대기열이 가득 찼습니다.')
                                    self.save_packet(observed, client, upward, raw, decision, '대기열 초과')
                                else:
                                    order += 1
                                    heapq.heappush(pending, (observed[1]+decision.delay, order,
                                                            send_socket, to, observed, client, upward, raw, decision))
                        except OSError as error:
                            self.record('socket_error', str(error))
                    while pending and pending[0][0] <= time.monotonic():
                        _, _, outgoing, to, observed, client, upward, raw, decision = heapq.heappop(pending)
                        try:
                            if to is None:
                                outgoing.send(decision.data)
                            else:
                                outgoing.sendto(decision.data, to)
                            self.record('forwarded')
                            self.save_packet(observed, client, upward, raw, decision)
                        except OSError as error:
                            self.record('socket_error', str(error))
                            self.save_packet(observed, client, upward, raw, decision, f'송신 오류: {error}')
            finally:
                for upstream in connections.values():
                    upstream.close()
                self.socket.close()

    def apply(self, raw, client, upward):
        self.record('observed')
        self.record('toward_server' if upward else 'from_server')
        arrow = '클라이언트 → 서버' if upward else '서버 → 클라이언트'
        try:
            chat = decode_packet(raw)
        except (ProtocolError, ValueError, RecursionError):
            chat = None
        tag = chat.kind if chat else 'UDP'
        subject = f'{arrow} · {client[1]} · {tag}'
        if tag in ('SYN', 'SYN_ACK', 'HELLO_OK', 'HEARTBEAT', 'HEARTBEAT_ACK'):
            self.record('handshake', subject)
        if chat and chat.kind == 'SYN':
            for key in [key for key in self.recent if key[0] == client]:
                del self.recent[key]
        if chat and chat.kind == 'CHAT' and chat.seq is not None:
            subject += f' SEQ {chat.seq}'
            key = (client, upward, chat.seq)
            if key in self.recent:
                self.record('repeated', f'{subject} · 같은 SEQ 재관측')
            self.recent[key] = None
            self.recent.move_to_end(key)
            if len(self.recent) > 8000:
                self.recent.popitem(last=False)
        elif chat and chat.ack is not None:
            subject += f' ACK {chat.ack}'
        with self.config_lock:
            cfg = self.config
            if (cfg.direction not in ('양방향', arrow)) or (cfg.kind not in ('전체', tag)):
                return [Decision(raw)]
            if self.random.random()*100 < cfg.loss:
                self.record('dropped', f'{subject} · 의도적 폐기')
                return [Decision(raw, actions=('의도적 폐기',), drop=True)]
            actions = []
            delay = max(0, cfg.delay + self.random.uniform(-cfg.jitter,cfg.jitter))
            if self.random.random()*100 < cfg.reorder:
                delay += max(30, cfg.delay)
                actions.append('추가 지연')
                self.record('reordered', f'{subject} · 추가 지연 {delay:.1f}ms')
            if delay:
                actions.append(f'지연 {delay:.1f} ms')
                self.record('delayed')
            if raw and self.random.random()*100 < cfg.corrupt:
                position = self.random.randrange(len(raw))
                raw = raw[:position] + bytes([raw[position] ^ 1]) + raw[position+1:]
                actions.append(f'비트 손상 · 바이트 {position}')
                self.record('corrupted', f'{subject} · UDP 페이로드 바이트 {position}의 비트 변경')
            result = [Decision(raw, delay/1000, tuple(actions))]
            if self.random.random()*100 < cfg.duplicate:
                result.append(Decision(raw, delay/1000+.005, (*actions, '복제')))
                self.record('duplicated', f'{subject} · 복제')
            return result

