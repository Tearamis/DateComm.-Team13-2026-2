"""계획서에 명시한 UDP 기반 연결관리, ACK/재전송, 순서보장, CRC32, 흐름제어.
TCP 구현이 아닌 별도의 교육용 응용 프로토콜이다.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, field
import random
import socket
import threading
import time
from protocol import Kind, Packet, ProtocolError, checksum_valid, decode_packet, encode_packet, with_checksum, message_valid

Address = tuple[str, int]
RETRANSMIT_TIMEOUT = 0.30
MAX_RETRIES = 12
DEFAULT_WINDOW = 4


def udp_peer_unavailable(error: OSError) -> bool:
    """A failed UDP destination must not stop a shared receive socket."""
    return getattr(error, 'winerror', None) in (10054, 10061) or isinstance(
        error, (ConnectionResetError, ConnectionRefusedError)
    )

@dataclass
class Pending:
    raw: bytes
    sent_at: float
    retries: int = 0

@dataclass
class PeerState:
    connection_state: str = 'CLOSED'
    next_seq: int = 1
    expected_seq: int = 1
    unacked: dict[int, Pending] = field(default_factory=dict)
    recv_buffer: dict[int, Packet] = field(default_factory=dict)
    pending_messages: deque[Packet] = field(default_factory=deque)
    send_window: int = DEFAULT_WINDOW
    remote_window: int = DEFAULT_WINDOW
    recv_window: int = DEFAULT_WINDOW
    congestion_window: float = float(DEFAULT_WINDOW)
    handshake_raw: bytes | None = None
    handshake_sent_at: float = 0.
    handshake_retries: int = 0
    fin_raw: bytes | None = None
    fin_sent_at: float = 0.
    fin_retries: int = 0
    failures: list[int] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=lambda: {'data_sent':0,'data_delivered':0,'retransmitted':0,'checksum_rejected':0,'simulated_loss':0,'ack_received':0})

class ReliableUDP:
    def __init__(self, udp_socket: socket.socket, loss_rate: float = 0., delay_ms: int = 0, seed: int = 1):
        if not 0 <= loss_rate <= 1 or delay_ms < 0:
            raise ValueError('loss_rate must be 0..1, delay_ms >= 0')
        self.sock = udp_socket
        self.peers: dict[Address, PeerState] = {}
        self.lock = threading.RLock()
        self.loss_rate, self.delay_ms = loss_rate, delay_ms
        self.random = random.Random(seed)
        self.delayed: list[tuple[float, bytes, Address]] = []

    def get_peer(self, address: Address) -> PeerState:
        with self.lock:
            return self.peers.setdefault(address, PeerState())

    def forget_peer(self, address: Address) -> None:
        with self.lock:
            peer = self.peers.pop(address, None)
            if peer is not None:
                peer.connection_state = 'CLOSED'
            self.delayed = [item for item in self.delayed if item[2] != address]

    def is_established(self, address: Address) -> bool:
        return self.get_peer(address).connection_state == 'ESTABLISHED'

    def is_closed(self, address: Address) -> bool:
        return self.get_peer(address).connection_state == 'CLOSED'

    def _wire(self, raw: bytes, address: Address) -> None:
        peer = self.get_peer(address)
        if self.random.random() < self.loss_rate:
            peer.stats['simulated_loss'] += 1
            return
        if self.delay_ms:
            self.delayed.append((time.monotonic()+self.delay_ms/1000, raw, address))
        else:
            self._send_datagram(raw, address)

    def _send_datagram(self, raw: bytes, address: Address) -> None:
        try:
            self.sock.sendto(raw, address)
        except OSError as error:
            if not udp_peer_unavailable(error):
                raise

    def _send_packet(self, packet: Packet, address: Address) -> bytes:
        raw = encode_packet(with_checksum(packet))
        self._wire(raw, address)
        return raw

    def connect(self, address: Address) -> None:
        with self.lock:
            peer = self.get_peer(address)
            if peer.connection_state not in ('CLOSED',):
                return
            raw = self._send_packet(Packet(Kind.SYN, flags=['SYN'], window=peer.recv_window), address)
            peer.connection_state = 'SYN_SENT'
            peer.handshake_raw = raw
            peer.handshake_sent_at = time.monotonic()
            peer.handshake_retries = 0

    def send(self, packet: Packet, address: Address) -> bool:
        with self.lock:
            peer = self.get_peer(address)
            if packet.kind != Kind.CHAT:
                self._send_packet(packet, address)
                return True
            if peer.connection_state != 'ESTABLISHED' or not message_valid(packet.message):
                return False
            packet.data_length = len(packet.message.encode('utf-8'))
            packet.seq = peer.next_seq
            packet.window = peer.recv_window
            peer.next_seq += 1
            peer.pending_messages.append(packet)
            self._flush_queue(address, peer)
            return True

    def _flush_queue(self, address: Address, peer: PeerState) -> None:
        allowed = min(peer.send_window, peer.remote_window, int(peer.congestion_window))
        while peer.connection_state in ('ESTABLISHED', 'DRAINING') and peer.pending_messages and len(peer.unacked) < allowed:
            packet = peer.pending_messages.popleft()
            raw = self._send_packet(packet, address)
            peer.unacked[packet.seq] = Pending(raw, time.monotonic())
            peer.stats['data_sent'] += 1

    def _send_ack(self, address: Address, peer: PeerState, seq: int) -> None:
        available = max(0, peer.recv_window - len(peer.recv_buffer))
        self._send_packet(Packet(Kind.ACK, ack=seq, flags=['ACK'], window=available), address)

    def receive(self, raw: bytes, address: Address) -> list[Packet]:
        try:
            packet = decode_packet(raw)
            valid_crc = checksum_valid(packet)
        except (ProtocolError, UnicodeError, RecursionError):
            return []
        if not valid_crc:
            self.get_peer(address).stats['checksum_rejected'] += 1
            return []
        with self.lock:
            if packet.kind == Kind.HEARTBEAT_ACK and address not in self.peers:
                return []
            peer = self.get_peer(address)
            # ACK는 해당 세션의 정보일 때만 활용한다.
            if packet.kind == Kind.SYN:
                if peer.connection_state in ('ESTABLISHED', 'DRAINING'):
                    self._send_packet(Packet(Kind.SYN_ACK, flags=['SYN','ACK'], window=peer.recv_window), address)
                    return []
                if peer.connection_state == 'SYN_RECEIVED':
                    self._wire(peer.handshake_raw, address)
                    return []
                peer.connection_state = 'SYN_RECEIVED'
                peer.handshake_raw = self._send_packet(Packet(Kind.SYN_ACK, flags=['SYN','ACK'], window=peer.recv_window), address)
                peer.handshake_sent_at = time.monotonic()
                peer.handshake_retries = 0
                return []
            if packet.kind == Kind.SYN_ACK and peer.connection_state in ('SYN_SENT','ESTABLISHED'):
                peer.remote_window = packet.window if packet.window is not None else DEFAULT_WINDOW
                self._send_packet(Packet(Kind.ACK, flags=['ACK'], window=peer.recv_window), address)
                peer.connection_state = 'ESTABLISHED'
                peer.handshake_raw = None
                return []
            if packet.kind == Kind.ACK:
                if peer.connection_state == 'SYN_RECEIVED' and packet.ack is None:
                    peer.connection_state = 'ESTABLISHED'
                    peer.handshake_raw = None
                    return []
                if peer.connection_state not in ('ESTABLISHED', 'DRAINING'):
                    return []
                if packet.ack is not None:
                    if packet.ack in peer.unacked:
                        peer.unacked.pop(packet.ack)
                        peer.stats['ack_received'] += 1
                        peer.congestion_window = min(
                            float(peer.send_window), peer.congestion_window + 1 / peer.congestion_window
                        )
                    if packet.window is not None:
                        peer.remote_window = max(0, packet.window)
                    self._flush_queue(address, peer)
                return []
            if packet.kind == Kind.FIN:
                self._send_packet(Packet(Kind.FIN_ACK, flags=['FIN','ACK'], window=peer.recv_window), address)
                was_open = peer.connection_state != 'CLOSED'
                peer.connection_state = 'CLOSED'
                peer.handshake_raw = peer.fin_raw = None
                peer.unacked.clear(); peer.pending_messages.clear(); peer.recv_buffer.clear()
                return [Packet(Kind.FIN)] if was_open else []
            if packet.kind == Kind.FIN_ACK and peer.connection_state == 'FIN_WAIT':
                peer.connection_state = 'CLOSED'
                peer.fin_raw = None
                return []
            if packet.kind != Kind.CHAT:
                # 초기 접속 확인 HELLO가 SYN의 최종 ACK 분실 시 도착할 수 있음
                if packet.kind == Kind.HELLO and peer.connection_state == 'SYN_RECEIVED':
                    peer.connection_state = 'ESTABLISHED'; peer.handshake_raw = None
                return [packet] if peer.connection_state == 'ESTABLISHED' else []
            if peer.connection_state == 'SYN_RECEIVED':
                peer.connection_state = 'ESTABLISHED'; peer.handshake_raw = None
            if peer.connection_state not in ('ESTABLISHED', 'DRAINING') or packet.seq is None or packet.seq < 1:
                return []
            if packet.data_length != len(packet.message.encode('utf-8')) or not message_valid(packet.message):
                return []
            seq = packet.seq
            if seq < peer.expected_seq:
                self._send_ack(address, peer, seq)
                return []
            if seq > peer.expected_seq:
                if seq in peer.recv_buffer:
                    self._send_ack(address, peer, seq)
                elif seq - peer.expected_seq < peer.recv_window and len(peer.recv_buffer) < peer.recv_window:
                    peer.recv_buffer[seq] = packet
                    self._send_ack(address, peer, seq)
                return []
            delivered = [packet]
            peer.expected_seq += 1
            while peer.expected_seq in peer.recv_buffer:
                delivered.append(peer.recv_buffer.pop(peer.expected_seq))
                peer.expected_seq += 1
            peer.stats['data_delivered'] += len(delivered)
            # 수신 버퍼 정리 후 가용 크기를 ACK에 실어 광고한다.
            for item in delivered:
                self._send_ack(address, peer, item.seq)
            return delivered

    def tick(self) -> None:
        now = time.monotonic()
        with self.lock:
            ready = [(raw, addr) for due, raw, addr in self.delayed if due <= now]
            self.delayed = [(due, raw, addr) for due, raw, addr in self.delayed if due > now]
            for raw, address in ready:
                self._send_datagram(raw, address)
            for address, peer in list(self.peers.items()):
                if peer.handshake_raw is not None and peer.connection_state in ('SYN_SENT','SYN_RECEIVED'):
                    if now-peer.handshake_sent_at >= RETRANSMIT_TIMEOUT:
                        if peer.handshake_retries >= MAX_RETRIES:
                            peer.connection_state = 'CLOSED'; peer.handshake_raw = None
                        else:
                            self._wire(peer.handshake_raw, address)
                            peer.handshake_retries += 1; peer.handshake_sent_at = now
                reduced_window = False
                for seq, pending in list(peer.unacked.items()):
                    if now-pending.sent_at < RETRANSMIT_TIMEOUT:
                        continue
                    if pending.retries >= MAX_RETRIES:
                        # 누락된 첫 데이터로 이후 순서가 영구적으로 막히지 않도록 세션을 실패 종료.
                        peer.failures.append(seq)
                        peer.unacked.clear(); peer.pending_messages.clear()
                        peer.connection_state = 'CLOSED'
                        break
                    if not reduced_window:
                        peer.congestion_window = max(1.0, peer.congestion_window / 2)
                        reduced_window = True
                    self._wire(pending.raw, address)
                    pending.sent_at = now; pending.retries += 1
                    peer.stats['retransmitted'] += 1
                if peer.fin_raw and peer.connection_state == 'FIN_WAIT' and now-peer.fin_sent_at >= RETRANSMIT_TIMEOUT:
                    if peer.fin_retries >= MAX_RETRIES:
                        peer.connection_state = 'CLOSED'; peer.fin_raw = None
                    else:
                        self._wire(peer.fin_raw, address)
                        peer.fin_sent_at = now; peer.fin_retries += 1
                if peer.connection_state in ('ESTABLISHED', 'DRAINING'):
                    self._flush_queue(address, peer)
                if peer.connection_state == 'DRAINING' and not peer.unacked and not peer.pending_messages:
                    self._start_fin(address, peer)

    def _start_fin(self, address: Address, peer: PeerState) -> None:
        raw = self._send_packet(Packet(Kind.FIN, flags=['FIN'], window=peer.recv_window), address)
        peer.connection_state = 'FIN_WAIT'
        peer.fin_raw = raw
        peer.fin_sent_at = time.monotonic()
        peer.fin_retries = 0

    def close(self, address: Address) -> None:
        """마지막 CHAT의 ACK를 확인한 후 FIN을 전송한다."""
        with self.lock:
            peer = self.get_peer(address)
            if peer.connection_state != 'ESTABLISHED':
                return
            if peer.unacked or peer.pending_messages:
                peer.connection_state = 'DRAINING'
                self._flush_queue(address, peer)
            else:
                self._start_fin(address, peer)
