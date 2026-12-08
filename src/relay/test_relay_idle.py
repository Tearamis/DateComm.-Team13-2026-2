import socket
import time
import unittest

from relay import Impairments, Relay


class IdleRelayTests(unittest.TestCase):
    def test_inactive_relay_socket_is_reclaimed_and_can_rejoin(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            receiver.bind(('127.0.0.1',0))
            receiver.settimeout(2)
            relay=Relay(('127.0.0.1',0),receiver.getsockname(),Impairments(),idle_timeout=.15)
            try:
                sender.sendto(b'test',relay.address)
                self.assertEqual(receiver.recvfrom(2048)[0], b'test')
                deadline=time.monotonic()+2
                while not relay.snapshot('expired')[0].get('expired'):
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(.02)
                sender.sendto(b'back',relay.address)
                self.assertEqual(receiver.recvfrom(2048)[0], b'back')
            finally:
                relay.close()


if __name__=='__main__':
    unittest.main()
