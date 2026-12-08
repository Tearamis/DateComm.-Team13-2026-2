"""Local end-to-end checks for the desktop chat application protocol."""
import base64
from io import BytesIO
from PIL import Image
from queue import Empty, Queue
import time
import unittest
from uuid import uuid4

from chat_frames import CHUNK, pack, unpack
from client import ChatClient
from server import ChatServer


class AppChatTests(unittest.TestCase):
    def setUp(self):
        self.server = ChatServer('127.0.0.1', 0)
        self.server.start()
        self.addCleanup(self.server.shutdown)

    def client(self, name):
        events = Queue()
        client = ChatClient('127.0.0.1', self.server.address[1], notify=lambda _: None,
                            on_message=lambda text: events.put(unpack(text)))
        self.addCleanup(client.shutdown)
        self.assertTrue(client.connect())
        self.assertTrue(client.send_message(pack('join', name=name)))
        welcome = self.read(events, 'welcome')
        return client, events, welcome['peer']

    def read(self, events, kind):
        deadline = time.perf_counter() + 3
        while time.perf_counter() < deadline:
            try:
                frame = events.get(timeout=max(0, deadline - time.perf_counter()))
            except Empty:
                break
            if frame and frame['kind'] == kind:
                return frame
        self.fail(f'{kind} frame not received')

    def test_broadcast_and_private_routing(self):
        alice, _, aid = self.client('앨리스')
        _, bob_messages, bid = self.client('밥')
        _, charlie_messages, _ = self.client('찰리')
        self.assertTrue(alice.send_message(pack('text', to=0, text='모두 안녕')))
        for queue in (bob_messages, charlie_messages):
            msg = self.read(queue, 'text')
            self.assertEqual((msg['text'], msg['peer'], msg['private']), ('모두 안녕', aid, False))
        self.assertTrue(alice.send_message(pack('text', to=bid, text='개인 메시지')))
        self.assertTrue(self.read(bob_messages, 'text')['private'])
        with self.assertRaises(Empty):
            charlie_messages.get(timeout=0.15)

    def test_private_image_fragments_arrive_in_order_and_match(self):
        alice, _, aid = self.client('앨리스')
        _, bob_messages, bid = self.client('밥')
        stream = BytesIO()
        Image.effect_noise((96, 96), 25).save(stream, format='WEBP')
        payload = stream.getvalue()
        metadata = dict(to=bid, id=uuid4().hex, size=len(payload))
        self.assertTrue(alice.send_message(pack('file_start', **metadata, name='예시.png', index=0, chunk='')))
        for index, pos in enumerate(range(0, len(payload), CHUNK)):
            encoded = base64.b64encode(payload[pos:pos + CHUNK]).decode('ascii')
            self.assertTrue(alice.send_message(pack('file', **metadata, index=index, chunk=encoded)))
        start = self.read(bob_messages, 'file_start')
        self.assertEqual((start['peer'], start['name'], start['size']), (aid, '예시.png', len(payload)))
        reconstructed = b''
        for index in range((len(payload) + CHUNK - 1) // CHUNK):
            frame = self.read(bob_messages, 'file')
            self.assertEqual(frame['index'], index)
            reconstructed += base64.b64decode(frame['chunk'], validate=True)
        self.assertEqual(reconstructed, payload)


    def test_server_rejects_non_image_and_fake_image(self):
        alice, messages, _ = self.client('앨리스')
        _, bob_messages, bid = self.client('밥')
        data = b'This is not an image'
        metadata = dict(to=bid, id=uuid4().hex, size=len(data))
        self.assertTrue(alice.send_message(pack('file_start', **metadata, name='notes.txt', index=0, chunk='')))
        self.assertIn('이미지 파일만', self.read(messages, 'error')['text'])
        self.assertTrue(alice.send_message(pack('file_start', **metadata, name='fake.png', index=0, chunk='')))
        self.assertTrue(alice.send_message(pack('file', **metadata, index=0, chunk=base64.b64encode(data).decode('ascii'))))
        self.assertIn('유효한 압축 이미지', self.read(messages, 'error')['text'])
        while not bob_messages.empty():
            self.assertNotIn(bob_messages.get()['kind'], ('file_start', 'file'))


if __name__ == '__main__':
    unittest.main()

