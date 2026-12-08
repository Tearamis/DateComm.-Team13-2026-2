"""계획서의 다중 클라이언트·흐름 제어·종료·실패 처리를 위한 회귀 테스트."""
from __future__ import annotations

import contextlib
import io
import socket
import time
import unittest

from client import ChatClient
from server import ChatServer
from protocol import Kind, Packet, encode_packet, with_checksum
from reliability import DEFAULT_WINDOW, MAX_RETRIES, RETRANSMIT_TIMEOUT, ReliableUDP


def wait_until(predicate, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class ResetOnce:
    def __init__(self, wrapped):
        self.wrapped = wrapped
        self.pending_reset = True

    def recvfrom(self, size):
        if self.pending_reset:
            self.pending_reset = False
            raise ConnectionResetError(10054, 'simulated Windows UDP peer reset')
        return self.wrapped.recvfrom(size)

    def __getattr__(self, name):
        return getattr(self.wrapped, name)


class RecoveryIntegrationTests(unittest.TestCase):
    def test_peer_reset_does_not_stop_server_or_client_receive_loop(self):
        server = ChatServer('127.0.0.1', 0)
        client = ChatClient(*server.address)
        server.sock = ResetOnce(server.sock)
        client.sock = ResetOnce(client.sock)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as received:
                server.start()
                self.assertTrue(client.connect())
                self.assertFalse(server.sock.pending_reset)
                self.assertFalse(client.sock.pending_reset)
                self.assertTrue(client.send_message('reset recovery'))
                self.assertTrue(wait_until(lambda: 'reset recovery' in received.getvalue()))
                self.assertTrue(server._receiver.is_alive())
        finally:
            client.shutdown()
            server.shutdown()


class HeartbeatIntegrationTests(unittest.TestCase):
    def test_unresponsive_client_expires_without_reusing_its_number(self):
        server = ChatServer('127.0.0.1', 0, heartbeat_interval=.20)
        first = ChatClient(*server.address)
        second = ChatClient(*server.address)
        with contextlib.redirect_stdout(io.StringIO()):
            server.start()
            try:
                self.assertTrue(first.connect())
                self.assertTrue(wait_until(lambda: first._last_heartbeat is not None))
                number = next(iter(server.clients))
                address = server.clients[number]
                original = server.heartbeats[number].last_response
                self.assertTrue(wait_until(lambda: server.heartbeats[number].last_response > original))
                first._stop.set()
                first._receiver.join(timeout=.5)
                first.sock.close()  # Abrupt disappearance: no FIN.
                self.assertTrue(wait_until(lambda: address not in server.address_to_id))
                self.assertNotIn(number, server.clients)
                self.assertNotIn(number, server.heartbeats)
                self.assertNotIn(address, server.transport.peers)
                self.assertTrue(second.connect())
                self.assertGreater(next(iter(server.clients)), number)
            finally:
                first.shutdown()
                second.shutdown()
                server.shutdown()


class TwoClientIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = ChatServer('127.0.0.1', 0)
        self.a = ChatClient('127.0.0.1', self.server.address[1])
        self.b = ChatClient('127.0.0.1', self.server.address[1])
        self.output = io.StringIO()
        self.redirect = contextlib.redirect_stdout(self.output)
        self.redirect.__enter__()
        self.server.start()

    def tearDown(self):
        self.a.shutdown()
        self.b.shutdown()
        self.server.shutdown()
        self.redirect.__exit__(None, None, None)

    def test_independent_sessions_and_targeted_server_messages(self):
        self.assertTrue(self.a.connect())
        self.assertTrue(self.b.connect())
        self.assertTrue(wait_until(lambda: len(self.server.clients) == 2))
        with self.server._lock:
            ia = self.server.address_to_id[('127.0.0.1', self.a.sock.getsockname()[1])]
            ib = self.server.address_to_id[('127.0.0.1', self.b.sock.getsockname()[1])]
        self.assertNotEqual(ia, ib)
        self.assertTrue(self.server.send_message('A 수신', ia))
        self.assertTrue(wait_until(lambda: self.a.transport.get_peer(self.a.server).stats['data_delivered'] == 1))
        self.assertEqual(self.b.transport.get_peer(self.b.server).stats['data_delivered'], 0)
        self.assertTrue(self.server.send_message('B 수신', ib))
        self.assertTrue(wait_until(lambda: self.b.transport.get_peer(self.b.server).stats['data_delivered'] == 1))
        self.assertEqual(self.a.transport.get_peer(self.a.server).stats['data_delivered'], 1)
        self.assertTrue(self.a.send_message('A 송신'))
        self.assertTrue(self.b.send_message('B 송신'))
        self.assertTrue(wait_until(lambda: 'A 송신' in self.output.getvalue() and 'B 송신' in self.output.getvalue()))
        self.assertEqual(self.server.transport.get_peer(('127.0.0.1', self.a.sock.getsockname()[1])).expected_seq, 2)
        self.assertEqual(self.server.transport.get_peer(('127.0.0.1', self.b.sock.getsockname()[1])).expected_seq, 2)

    def test_client_id_stays_fixed_when_other_disconnects(self):
        self.assertTrue(self.a.connect())
        self.assertTrue(self.b.connect())
        self.assertTrue(wait_until(lambda: len(self.server.clients) == 2))
        id_a = self.server.address_to_id[('127.0.0.1', self.a.sock.getsockname()[1])]
        id_b = self.server.address_to_id[('127.0.0.1', self.b.sock.getsockname()[1])]
        self.a.shutdown()
        self.assertTrue(wait_until(lambda: len(self.server.clients) == 1))
        self.assertEqual(self.server.clients[id_b], ('127.0.0.1', self.b.sock.getsockname()[1]))
        self.assertFalse(self.server.send_message('없는 대상', id_a))
        self.assertTrue(self.server.send_message('남은 대상', id_b))
        self.assertTrue(wait_until(lambda: self.b.transport.get_peer(self.b.server).stats['data_delivered'] == 1))


class TransportBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.addr = ('127.0.0.1', 59999)
        self.udp = ReliableUDP(self.sock)
        self.peer = self.udp.get_peer(self.addr)
        self.peer.connection_state = 'ESTABLISHED'

    def tearDown(self):
        self.sock.close()

    def test_utf8_size_not_character_count(self):
        self.assertFalse(self.udp.send(Packet(Kind.CHAT, '가' * 342), self.addr))
        self.assertTrue(self.udp.send(Packet(Kind.CHAT, '가' * 341), self.addr))
        self.assertEqual(self.peer.next_seq, 2)
        self.assertEqual(len(self.peer.unacked), 1)

    def test_declared_length_must_match_payload(self):
        raw = encode_packet(with_checksum(Packet(Kind.CHAT, '안녕', seq=1, data_length=1)))
        self.assertEqual(self.udp.receive(raw, self.addr), [])
        self.assertEqual(self.peer.expected_seq, 1)

    def test_pending_messages_are_drained_before_fin(self):
        self.assertTrue(self.udp.send(Packet(Kind.CHAT, '마지막 메시지'), self.addr))
        self.udp.close(self.addr)
        self.assertEqual(self.peer.connection_state, 'DRAINING')
        self.udp.receive(encode_packet(with_checksum(Packet(Kind.ACK, ack=1, window=DEFAULT_WINDOW))), self.addr)
        self.udp.tick()
        self.assertEqual(self.peer.connection_state, 'FIN_WAIT')

    def test_flow_control_queues_when_receiver_window_zero(self):
        self.peer.remote_window = 0
        self.assertTrue(self.udp.send(Packet(Kind.CHAT, '대기'), self.addr))
        self.assertEqual(len(self.peer.unacked), 0)
        self.assertEqual(len(self.peer.pending_messages), 1)
        self.udp.receive(encode_packet(with_checksum(Packet(Kind.ACK, ack=0, window=2))), self.addr)
        self.assertEqual(len(self.peer.unacked), 1)

    def test_congestion_window_halves_on_timeout_and_recovers_on_ack(self):
        self.udp.send(Packet(Kind.CHAT, '재전송'), self.addr)
        self.peer.unacked[1].sent_at -= RETRANSMIT_TIMEOUT + 0.01
        self.udp.tick()
        self.assertEqual(self.peer.congestion_window, DEFAULT_WINDOW / 2)
        ack = encode_packet(with_checksum(Packet(Kind.ACK, ack=1, window=DEFAULT_WINDOW)))
        self.udp.receive(ack, self.addr)
        self.assertGreater(self.peer.congestion_window, DEFAULT_WINDOW / 2)
        recovered = self.peer.congestion_window
        self.udp.receive(ack, self.addr)
        self.assertEqual(self.peer.congestion_window, recovered)

    def test_retry_limit_marks_failure_and_closes_session(self):
        self.assertTrue(self.udp.send(Packet(Kind.CHAT, '실패 예상'), self.addr))
        for _ in range(MAX_RETRIES + 1):
            if self.peer.connection_state == 'CLOSED':
                break
            self.peer.unacked[1].sent_at -= RETRANSMIT_TIMEOUT + 0.01
            self.udp.tick()
        self.assertEqual(self.peer.connection_state, 'CLOSED')
        self.assertEqual(self.peer.failures, [1])


if __name__ == '__main__':
    unittest.main()

