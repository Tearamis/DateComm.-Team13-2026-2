import unittest

from packet_layout import wire_spans


class PacketLayoutTests(unittest.TestCase):
    def test_ranges_cover_original_utf8_exactly(self):
        raw = '{"message":"한글😀", "seq":123,"flags":["ACK"]}'.encode()
        parts = wire_spans(raw)
        self.assertEqual(b''.join(raw[s.start:s.stop] for s in parts),raw)
        self.assertEqual(sum(s.width for s in parts),len(raw))
        message = next(s for s in parts if s.key == 'message')
        self.assertEqual(raw[message.start:message.stop],'"message":"한글😀"'.encode())
        self.assertEqual(message.value,'한글😀')

    def test_preserves_wire_escaping_and_duplicate_keys(self):
        raw = b' { "x" : "a\\\"b", "x": null } '
        parts = [s for s in wire_spans(raw) if s.key=='x']
        self.assertEqual([p.value for p in parts],['a"b',None])
        self.assertEqual(raw[parts[0].start:parts[0].stop],b'"x" : "a\\\"b"')

    def test_opaque_fallback_and_absent_payload(self):
        for raw in (b'{"a":1,}',b'{"a":\xff}',b'hello'):
            (opaque,)=wire_spans(raw)
            self.assertEqual((opaque.key,opaque.start,opaque.stop),('opaque',0,len(raw)))
        self.assertEqual(wire_spans(None),[])


if __name__=='__main__':
    unittest.main()
