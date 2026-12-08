import socket
import time
import unittest
from dataclasses import replace

from relay import Impairments, Relay


class LiveSettingsTests(unittest.TestCase):
    def test_keeps_endpoint_mapping_and_queued_packet_schedule(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            receiver.bind(('127.0.0.1',0))
            receiver.settimeout(2)
            config = Impairments()
            relay = Relay(('127.0.0.1',0),receiver.getsockname(),config)
            try:
                sender.sendto(b'before',relay.address)
                data,source = receiver.recvfrom(2048)
                self.assertEqual(data,b'before')
                relay.update_config(replace(config,delay=700))
                sender.sendto(b'queued',relay.address)
                deadline=time.monotonic()+.5
                while not relay.snapshot('delayed')[0].get('delayed'):
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(.01)
                relay.update_config(config)
                sender.sendto(b'next',relay.address)
                self.assertEqual(receiver.recvfrom(2048),(b'next',source))
                self.assertEqual(receiver.recvfrom(2048),(b'queued',source))
                relay.update_config(replace(config,loss=100))
                sender.sendto(b'drop',relay.address)
                deadline=time.monotonic()+1
                while not relay.snapshot('dropped')[0].get('dropped'):
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(.01)
                relay.update_config(config)
                sender.sendto(b'after',relay.address)
                self.assertEqual(receiver.recvfrom(2048),(b'after',source))
                self.assertEqual(relay.snapshot('settings_changed')[0]['settings_changed'],4)
            finally:
                relay.close()


if __name__=='__main__':
    unittest.main()
