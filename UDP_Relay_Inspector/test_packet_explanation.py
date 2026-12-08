import unittest

from chat_frames import pack
from packet_explanation import interpret, outcome
from protocol import Packet, encode_packet, with_checksum


class ExplanationTests(unittest.TestCase):
    def wire(self, kind, **fields):
        return encode_packet(with_checksum(Packet(kind, **fields)))

    def test_same_number_has_different_roles(self):
        a = self.wire('ACK', ack=1)
        b = self.wire('CHAT', seq=1)
        self.assertIn('1번 CHAT을 수신', interpret('ack',1,a))
        self.assertIn('수신 성공은 이 순번만으로 알 수 없습니다', interpret('seq',1,b))

    def test_checksum_failure_and_real_drop_are_different(self):
        raw = self.wire('CHAT', seq=1, message='한글', data_length=6)
        corrupt = raw.replace(b'"seq":1', b'"seq":2')
        self.assertIn('CRC32 불일치',outcome(raw,corrupt,('비트 손상',)))
        self.assertIn('의도적 폐기',outcome(raw,None,('의도적 폐기',)))
        self.assertIn('확인할 수 없습니다',outcome(raw,raw,()))

    def test_payload_length_and_message_scope(self):
        raw = self.wire('CHAT',message=pack('text',to=9,text='안녕'),data_length=3)
        self.assertIn('개인 메시지',interpret('message',pack('text',to=9,text='안녕'),raw))
        self.assertIn('길이 검증에서 거부',interpret('data_length',3,raw))


if __name__ == '__main__':
    unittest.main()

