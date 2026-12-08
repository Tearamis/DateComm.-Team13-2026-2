"""복수 UDP 클라이언트를 독립적으로 관리하는 콘솔 채팅 서버.

업로드된 server.py의 UDP 수신 스레드/콘솔 입력 구조를 유지하고,
실제로 동작하는 신뢰성 계층과 복수 세션을 결합했다.
"""
from __future__ import annotations

import argparse
import os
import base64
from collections import deque
from uuid import uuid4
from dataclasses import dataclass, field
from pathlib import PurePath

from PIL import Image
import socket
import threading
import time

from chat_frames import CHUNK, TEXT_LIMIT, pack, unpack, valid_name
from image_transfer import IMAGE_EXTENSIONS, PREVIEW_LIMIT, image_frames, verify_preview
from protocol import HEARTBEAT_INTERVAL, HEARTBEAT_MISSES, Kind, MAX_DATAGRAM, Packet, MAX_MESSAGE_BYTES, message_valid
from reliability import Address, ReliableUDP, udp_peer_unavailable


@dataclass
class Upload:
    id: str
    name: str
    target: int
    size: int
    started: float = field(default_factory=time.perf_counter)
    data: bytearray = field(default_factory=bytearray)


@dataclass
class Heartbeat:
    last_response: float
    next_probe: float
    tokens: deque[str] = field(default_factory=lambda: deque(maxlen=HEARTBEAT_MISSES))


class ChatServer:
    def __init__(self, host: str = '0.0.0.0', port: int = 5000, *,
                 heartbeat_interval: float = HEARTBEAT_INTERVAL):
        self.heartbeat_interval = heartbeat_interval
        self.heartbeats: dict[int, Heartbeat] = {}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(0.1)
        self.address = self.sock.getsockname()
        self.transport = ReliableUDP(self.sock)
        self.clients: dict[int, Address] = {}  # 번호는 접속 중 고정. 타 클라이언트에 재할당되지 않음.
        self.address_to_id: dict[Address, int] = {}
        self.next_client_id = 1
        self.nicknames: dict[int, str] = {}
        self.uploads: dict[int, Upload] = {}
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._receiver: threading.Thread | None = None
        self._reported_failures: set[tuple[Address, int]] = set()

    def start(self) -> None:
        print(f'[서버 시작] UDP {self.address[0]}:{self.address[1]}')
        print('[대기] 클라이언트를 기다립니다. 서버 송신: /to 번호 메시지; 종료: /quit')
        self._receiver = threading.Thread(target=self._receive_loop, daemon=True)
        self._receiver.start()

    def _check_connections(self) -> None:
        now = time.monotonic()
        with self._lock:
            for client_id, address in list(self.clients.items()):
                peer = self.transport.get_peer(address)
                for seq in peer.failures:
                    marker = (address, seq)
                    if marker not in self._reported_failures:
                        self._reported_failures.add(marker)
                        print(f'\n[전송 실패] 클라이언트 {client_id}, 패킷 #{seq}: 재전송 한도 초과')
                if peer.connection_state == 'CLOSED':
                    self._forget_client(client_id, address, '연결 종료')
                    continue
                heartbeat = self.heartbeats[client_id]
                if now - heartbeat.last_response >= self.heartbeat_interval * HEARTBEAT_MISSES:
                    self._forget_client(client_id, address, '연결 확인 무응답')
                elif now >= heartbeat.next_probe and peer.connection_state == 'ESTABLISHED':
                    token = uuid4().hex
                    heartbeat.tokens.append(token)
                    heartbeat.next_probe = now + self.heartbeat_interval
                    self.transport.send(Packet(Kind.HEARTBEAT, token), address)

    def _forget_client(self, client_id: int, address: Address, reason: str) -> None:
        self.clients.pop(client_id, None)
        self.address_to_id.pop(address, None)
        self.heartbeats.pop(client_id, None)
        self.transport.forget_peer(address)
        self._reported_failures = {marker for marker in self._reported_failures if marker[0] != address}
        self._remove_nickname(client_id)
        print(f'\n[{reason}] 클라이언트 {client_id}')

    def _receive_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, address = self.sock.recvfrom(MAX_DATAGRAM + 1)
            except socket.timeout:
                self.transport.tick()
                self._check_connections()
                continue
            except OSError as error:
                if udp_peer_unavailable(error):
                    self.transport.tick()
                    self._check_connections()
                    continue
                if not self._stop.is_set():
                    print(f'[수신 오류] {error}')
                break
            for packet in self.transport.receive(data, address):
                self._handle(packet, address)
            self.transport.tick()
            self._check_connections()

    def _handle(self, packet: Packet, address: Address) -> None:
        if packet.kind == Kind.HELLO:
            if not self.transport.is_established(address):
                return
            with self._lock:
                if address not in self.address_to_id:
                    client_id = self.next_client_id
                    self.next_client_id += 1
                    self.clients[client_id] = address
                    self.address_to_id[address] = client_id
                    now = time.monotonic()
                    self.heartbeats[client_id] = Heartbeat(now, now)
                    print(f'\n[연결] 클라이언트 {client_id} ({address[0]}:{address[1]})')
            self.transport.send(Packet(Kind.HELLO_OK), address)
            return

        if packet.kind == Kind.FIN:
            with self._lock:
                client_id = self.address_to_id.get(address)
                if client_id is not None:
                    self._forget_client(client_id, address, '종료 요청')
            return

        with self._lock:
            client_id = self.address_to_id.get(address)
            if client_id is not None and packet.kind == Kind.HEARTBEAT_ACK:
                heartbeat = self.heartbeats[client_id]
                if packet.message in heartbeat.tokens:
                    while heartbeat.tokens.popleft() != packet.message:
                        pass
                    heartbeat.last_response = time.monotonic()
                return
        if client_id is not None and packet.kind == Kind.CHAT and message_valid(packet.message):
            frame = unpack(packet.message)
            if frame is None:
                print(f'\n[클라이언트 {client_id}] {packet.message}')
            else:
                self._route_frame(client_id, frame)

    def _remove_nickname(self, client_id: int) -> None:
        self.uploads.pop(client_id, None)
        if self.nicknames.pop(client_id, None) is not None:
            for target in self.nicknames:
                self.send_message(pack('leave', peer=client_id), target)

    def _route_frame(self, client_id: int, frame: dict) -> None:
        kind = frame.get('kind')
        if kind == 'join':
            name = frame.get('name')
            if client_id in self.nicknames or not valid_name(name, 16):
                return
            for peer, nickname in self.nicknames.items():
                self.send_message(pack('join', peer=peer, name=nickname), client_id)
                self.send_message(pack('join', peer=client_id, name=name), peer)
            self.nicknames[client_id] = name
            self.send_message(pack('welcome', peer=client_id), client_id)
            return
        if client_id not in self.nicknames:
            return
        target = frame.get('to', 0)
        if type(target) is not int or target == client_id or (target != 0 and target not in self.nicknames):
            self.send_message(pack('error', text='상대가 연결되어 있지 않습니다.'), client_id)
            return
        fields = {'peer': client_id, 'private': target != 0}
        if kind == 'text':
            value = frame.get('text')
            if not isinstance(value, str) or not value.strip() or len(value.encode('utf-8')) > TEXT_LIMIT:
                return
            fields.update(text=value)
        elif kind in ('file_start', 'file'):
            self._receive_upload(client_id, target, frame)
            return
        else:
            return
        message = pack(kind, **fields)
        if not message_valid(message):
            self.send_message(pack('error', text='메시지가 패킷 길이 제한을 넘었습니다.'), client_id)
            return
        for peer in ((target,) if target else tuple(self.nicknames)):
            if peer != client_id:
                self.send_message(message, peer)


    def _receive_upload(self, client_id: int, target: int, frame: dict) -> None:
        image_id, size = frame.get('id'), frame.get('size')
        if (not isinstance(image_id, str) or len(image_id) != 32
                or type(size) is not int or not 0 < size <= PREVIEW_LIMIT):
            return
        if frame['kind'] == 'file_start':
            name = frame.get('name')
            if not valid_name(name, 64) or PurePath(name).suffix.lower() not in IMAGE_EXTENSIONS:
                self.send_message(pack('error', text='이미지 파일만 전송할 수 있습니다.'), client_id)
                return
            self.uploads[client_id] = Upload(image_id, name, target, size)
            return
        upload = self.uploads.get(client_id)
        if upload is None or (image_id, target, size) != (upload.id, upload.target, upload.size):
            return
        index, encoded = frame.get('index'), frame.get('chunk')
        if type(index) is not int or index * CHUNK != len(upload.data) or not isinstance(encoded, str):
            self.uploads.pop(client_id, None)
            return
        try:
            chunk = base64.b64decode(encoded, validate=True)
        except ValueError:
            chunk = b''
        if len(chunk) != min(CHUNK, size - len(upload.data)):
            self.uploads.pop(client_id, None)
            return
        upload.data.extend(chunk)
        if len(upload.data) != size:
            return
        del self.uploads[client_id]
        data = bytes(upload.data)
        try:
            verify_preview(data)
        except (OSError, ValueError, Image.DecompressionBombError):
            self.send_message(pack('error', text='유효한 압축 이미지가 아닙니다.'), client_id)
            return
        peers = (target,) if target else tuple(self.nicknames)
        upload_ms = round((time.perf_counter() - upload.started) * 1000)
        messages = tuple(image_frames(upload.name, data, peer=client_id, private=target != 0, upload_ms=upload_ms))
        for peer in peers:
            if peer == client_id or peer not in self.clients:
                continue
            with self.transport.lock:
                state = self.transport.get_peer(self.clients[peer])
                room = len(state.pending_messages) + len(messages) <= 2048
            if room:
                for message in messages:
                    self.send_message(message, peer)
            else:
                self.send_message(pack('error', text=f'{self.nicknames[peer]}의 이미지 수신 대기열이 가득 찼습니다.'), client_id)

    def send_message(self, message: str, client_number: int | None = None) -> bool:
        if not message_valid(message):
            return False
        with self._lock:
            if client_number is None:
                if len(self.clients) != 1:
                    return False
                address = next(iter(self.clients.values()))
            else:
                address = self.clients.get(client_number)
                if address is None:
                    return False
        if not self.transport.is_established(address):
            return False
        return self.transport.send(Packet(Kind.CHAT, message), address)

    def run(self) -> None:
        self.start()
        try:
            while not self._stop.is_set():
                try:
                    text = input()
                except (KeyboardInterrupt, EOFError):
                    break
                if text == '/quit':
                    break
                if not text.strip():
                    continue
                if text.startswith('/to '):
                    parts = text.split(' ', 2)
                    if len(parts) != 3 or not parts[1].isdigit() or not self.send_message(parts[2], int(parts[1])):
                        print('[안내] 사용법: /to 클라이언트번호 메시지 (유효한 번호와 메시지 확인)')
                elif not self.send_message(text):
                    if len(text.encode('utf-8')) > MAX_MESSAGE_BYTES:
                        print(f'[오류] UTF-8 기준 최대 {MAX_MESSAGE_BYTES}바이트입니다.')
                    else:
                        print('[안내] 연결된 클라이언트가 여러 명이면 /to 번호 메시지를 사용하세요.')
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        if self._stop.is_set():
            return
        with self._lock:
            peers = list(self.clients.values())
        for peer in peers:
            if self.transport.is_established(peer):
                self.transport.close(peer)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and any(not self.transport.is_closed(p) for p in peers):
            self.transport.tick()
            time.sleep(0.02)
        self._stop.set()
        self.sock.close()
        if self._receiver is not None and self._receiver is not threading.current_thread():
            self._receiver.join(timeout=1.0)
        print('[서버 종료]')


def disable_quick_edit() -> None:
    """Keep legacy Windows console selection from pausing the UDP server."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetStdHandle.argtypes = (wintypes.DWORD,)
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    handle = kernel.GetStdHandle(-10)  # STD_INPUT_HANDLE
    mode = wintypes.DWORD()
    if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel.SetConsoleMode(handle, (mode.value | 0x0080) & ~0x0040)


def main() -> None:
    parser = argparse.ArgumentParser(description='UDP 기반 신뢰성 다중 클라이언트 채팅 서버')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=5000)
    args = parser.parse_args()
    if os.name == 'nt':
        disable_quick_edit()
    ChatServer(args.host, args.port).run()


if __name__ == '__main__':
    main()
