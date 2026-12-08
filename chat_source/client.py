"""UDP 신뢰성 채팅 클라이언트 (서버와 1:1 채팅)."""
from __future__ import annotations

import argparse
import socket
import threading
import time

from protocol import HEARTBEAT_INTERVAL, HEARTBEAT_MISSES, Kind, MAX_DATAGRAM, MAX_MESSAGE_BYTES, Packet, message_valid
from reliability import Address, ReliableUDP, udp_peer_unavailable


class ChatClient:
    def __init__(self, host: str = '127.0.0.1', port: int = 5000, *, notify=print, on_message=None):
        self.notify = notify
        self.on_message = on_message
        self.server: Address = (socket.gethostbyname(host), port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('0.0.0.0', 0))
        self.sock.settimeout(0.1)
        self.transport = ReliableUDP(self.sock)
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._receiver: threading.Thread | None = None
        self._reported_failures: set[int] = set()
        self._last_heartbeat: float | None = None

    def connect(self, timeout: float = 4.0) -> bool:
        if self._receiver is None:
            self._receiver = threading.Thread(target=self._receive_loop, daemon=True)
            self._receiver.start()
        self.transport.connect(self.server)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self._stop.is_set() and not self.transport.is_established(self.server):
            time.sleep(0.02)
        if not self.transport.is_established(self.server):
            self.notify('[오류] 연결 설정 실패 (UDP 주소·포트·방화벽 확인)')
            return False
        while time.monotonic() < deadline and not self._stop.is_set() and not self._ready.is_set():
            # SYN의 마지막 ACK 또는 이 HELLO가 손실될 수 있어 반복 전송한다.
            self.transport.send(Packet(Kind.HELLO), self.server)
            self._ready.wait(0.15)
        if not self._ready.is_set():
            self.notify('[오류] 서버에 연결되었으나 채팅 등록 응답이 없습니다.')
            return False
        self.notify('[연결] 채팅을 시작합니다. /quit 입력 시 종료')
        return True

    def _check_failures(self) -> None:
        peer = self.transport.get_peer(self.server)
        for seq in peer.failures:
            if seq not in self._reported_failures:
                self._reported_failures.add(seq)
                self.notify(f'\n[전송 실패] 패킷 #{seq}: 재전송 한도 초과')
        if (self._last_heartbeat is not None
                and time.monotonic() - self._last_heartbeat >= HEARTBEAT_INTERVAL * HEARTBEAT_MISSES):
            self.notify('[연결 해제] 서버 연결 확인 신호가 60초 동안 오지 않았습니다.')
            self._stop.set()
        if peer.connection_state == 'CLOSED' and self._ready.is_set():
            self._stop.set()

    def _receive_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, address = self.sock.recvfrom(MAX_DATAGRAM + 1)
            except socket.timeout:
                self.transport.tick()
                self._check_failures()
                continue
            except OSError as error:
                if udp_peer_unavailable(error):
                    self.transport.tick()
                    self._check_failures()
                    continue
                if not self._stop.is_set():
                    self.notify(f'[수신 오류] {error}')
                self._stop.set()
                break
            if address != self.server:
                continue
            for packet in self.transport.receive(data, address):
                if packet.kind == Kind.HELLO_OK:
                    self._ready.set()
                elif packet.kind == Kind.HEARTBEAT:
                    self._last_heartbeat = time.monotonic()
                    self.transport.send(Packet(Kind.HEARTBEAT_ACK, packet.message), self.server)
                elif packet.kind == Kind.CHAT and self._ready.is_set() and message_valid(packet.message):
                    if self.on_message is None:
                        self.notify(f'\n[서버] {packet.message}')
                    else:
                        self.on_message(packet.message)
                elif packet.kind == Kind.FIN:
                    self.notify('\n[알림] 서버가 연결을 종료했습니다.')
                    self._stop.set()
                    break
            self.transport.tick()
            self._check_failures()

    @property
    def connected(self) -> bool:
        return self._ready.is_set() and not self._stop.is_set()

    def send_message(self, message: str) -> bool:
        if not self.connected or not message_valid(message):
            return False
        return self.transport.send(Packet(Kind.CHAT, message), self.server)

    def run(self) -> None:
        try:
            if not self.connect():
                return
            while not self._stop.is_set():
                try:
                    text = input()
                except (KeyboardInterrupt, EOFError):
                    break
                if text == '/quit':
                    break
                if not text.strip():
                    continue
                if not self.send_message(text):
                    if len(text.encode('utf-8')) > MAX_MESSAGE_BYTES:
                        self.notify(f'[오류] 메시지 길이는 UTF-8 기준 최대 {MAX_MESSAGE_BYTES}바이트입니다.')
                    else:
                        self.notify('[오류] 채팅 메시지를 보낼 수 없습니다.')
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        if not self._stop.is_set() and self.transport.is_established(self.server):
            try:
                self.transport.close(self.server)
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and not self.transport.is_closed(self.server):
                    self.transport.tick()
                    time.sleep(0.02)
            except OSError:
                pass
        self._stop.set()
        self.sock.close()
        if self._receiver is not None and self._receiver is not threading.current_thread():
            self._receiver.join(timeout=1.0)
        self.notify('[클라이언트 종료]')


def main() -> None:
    parser = argparse.ArgumentParser(description='UDP 신뢰성 채팅 클라이언트')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=5000)
    args = parser.parse_args()
    ChatClient(args.host, args.port).run()


if __name__ == '__main__':
    main()
