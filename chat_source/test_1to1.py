"""1:1 신뢰성 UDP 프로토콜 테스트."""

import contextlib
import io
import socket
import time
import unittest

from client import ChatClient
from protocol import Kind, Packet, ProtocolError, calculate_checksum, checksum_valid, decode_packet, encode_packet, with_checksum
from server import ChatServer


class ProtocolTests(unittest.TestCase):
    def test_packet_roundtrip(self):
        packet = Packet(Kind.CHAT, "안녕하세요", seq=1, ack=2, flags=["ACK"], window=4)
        with_checksum(packet)
        self.assertEqual(decode_packet(encode_packet(packet)), packet)

    def test_invalid_packet_is_rejected(self):
        with self.assertRaises(ProtocolError):
            decode_packet(b"invalid JSON")

    def test_checksum_detects_change(self):
        packet = Packet(Kind.CHAT, "원본", seq=1)
        with_checksum(packet)
        self.assertTrue(checksum_valid(packet))
        packet.message = "변경"
        self.assertFalse(checksum_valid(packet))
        self.assertNotEqual(packet.checksum, calculate_checksum(packet))


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = ChatServer("127.0.0.1", 0)
        self.client = ChatClient("127.0.0.1", self.server.address[1])
        self.captured = io.StringIO()
        self.redirect = contextlib.redirect_stdout(self.captured)
        self.redirect.__enter__()
        self.server.start()

    def tearDown(self):
        self.client.shutdown()
        self.server.shutdown()
        self.redirect.__exit__(None, None, None)

    def test_handshake_and_chat_both_ways(self):
        self.assertTrue(self.client.connect())
        for _ in range(50):
            if bool(self.server.clients):
                break
            time.sleep(0.02)
        self.assertIsNotNone(next(iter(self.server.clients)))
        self.assertTrue(self.client.transport.is_established(self.client.server))
        self.assertTrue(self.client.send_message("클라이언트→서버"))
        self.assertTrue(self.server.send_message("서버→클라이언트"))
        for _ in range(100):
            value = self.captured.getvalue()
            if "클라이언트→서버" in value and "서버→클라이언트" in value:
                break
            time.sleep(0.02)
        captured = self.captured.getvalue()
        self.assertIn("클라이언트→서버", captured)
        self.assertIn("서버→클라이언트", captured)

    def test_multiple_clients_isolated(self):
        extra = ChatClient("127.0.0.1", self.server.address[1])
        try:
            self.assertTrue(self.client.connect())
            self.assertTrue(extra.connect())
            self.assertEqual(len(self.server.clients), 2)
            self.assertTrue(self.server.send_message("첫 번째", 1))
            self.assertTrue(self.server.send_message("두 번째", 2))
            self.assertTrue(extra.send_message("추가 클라이언트"))
            for _ in range(80):
                if "추가 클라이언트" in self.captured.getvalue(): break
                time.sleep(0.02)
            self.assertIn("추가 클라이언트", self.captured.getvalue())
        finally:
            extra.shutdown()

    def test_server_cannot_send_without_peer(self):
        self.assertFalse(self.server.send_message("연결 전"))


class ReliabilityUnitTests(unittest.TestCase):
    """실제 UDP 소켓의 수신 루프와 분리해 순서/ACK/Window를 검증."""

    def setUp(self):
        from reliability import ReliableUDP
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.transport = ReliableUDP(self.sock)
        self.peer = ("127.0.0.1", 59998)
        self.transport.get_peer(self.peer).connection_state = "ESTABLISHED"

    def tearDown(self):
        self.sock.close()

    def incoming(self, sequence: int, text: str):
        return encode_packet(with_checksum(Packet(Kind.CHAT, text, seq=sequence, data_length=len(text.encode("utf-8")))))

    def test_out_of_order_and_duplicate(self):
        self.assertEqual(self.transport.receive(self.incoming(2, "두번째"), self.peer), [])
        delivered = self.transport.receive(self.incoming(1, "첫번째"), self.peer)
        self.assertEqual([p.message for p in delivered], ["첫번째", "두번째"])
        self.assertEqual(self.transport.receive(self.incoming(2, "두번째"), self.peer), [])

    def test_corruption_is_not_delivered(self):
        packet = with_checksum(Packet(Kind.CHAT, "원본", seq=1))
        packet.message = "손상"
        self.assertEqual(self.transport.receive(encode_packet(packet), self.peer), [])
        self.assertEqual(self.transport.get_peer(self.peer).expected_seq, 1)

    def test_send_window_limits_outstanding_packets(self):
        peer = self.transport.get_peer(self.peer)
        peer.send_window = 1
        self.transport.send(Packet(Kind.CHAT, "첫째"), self.peer)
        self.transport.send(Packet(Kind.CHAT, "둘째"), self.peer)
        self.assertEqual(list(peer.unacked), [1])
        self.assertEqual(len(peer.pending_messages), 1)
        ack = with_checksum(Packet(Kind.ACK, ack=1, window=4))
        self.transport.receive(encode_packet(ack), self.peer)
        self.assertEqual(list(peer.unacked), [2])
        self.assertEqual(len(peer.pending_messages), 0)

    def test_timeout_retransmits_pending_packet(self):
        from reliability import RETRANSMIT_TIMEOUT
        peer = self.transport.get_peer(self.peer)
        self.transport.send(Packet(Kind.CHAT, "재전송"), self.peer)
        peer.unacked[1].sent_at -= RETRANSMIT_TIMEOUT + 0.1
        self.transport.tick()
        self.assertEqual(peer.unacked[1].retries, 1)




class ExperimentTests(unittest.TestCase):
    def test_loss_comparison(self):
        from experiment import compare
        results = compare(0.15, 0, 20, seed=10)
        self.assertEqual(results[1]['delivered'], 20)
        self.assertTrue(results[1]['in_order'])
        self.assertGreaterEqual(results[1]['retransmissions'], 1)

    def test_delay_comparison(self):
        from experiment import compare
        results = compare(0, 5, 10)
        self.assertEqual(results[1]['delivered'], 10)

if __name__ == "__main__":
    unittest.main()
