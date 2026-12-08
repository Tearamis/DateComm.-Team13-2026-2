"""Integration test against the actual UDP Chat source directory."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import time

from relay import Impairments, Relay


def wait_for(predicate, timeout=4):
    deadline = time.perf_counter() + timeout
    while not predicate():
        if time.perf_counter() >= deadline:
            raise AssertionError('expected UDP Chat observation did not arrive')
        time.sleep(.01)


def main():
    source = Path(sys.argv[1]).resolve()
    sys.path.append(str(source))
    from client import ChatClient
    from server import ChatServer

    for direction, kind in [('클라이언트 → 서버', 'CHAT'), ('서버 → 클라이언트', 'ACK')]:
        console = io.StringIO()
        server = ChatServer('127.0.0.1', 0)
        with redirect_stdout(console):
            server.start()
            relay = Relay(('127.0.0.1', 0), server.address,
                          Impairments(loss=50, seed=1, kind=kind, direction=direction))
            replies = []
            client = ChatClient(*relay.address, notify=lambda _: None, on_message=replies.append)
            try:
                assert client.connect()
                assert client.send_message('장애 시험 메시지')
                wait_for(lambda: '장애 시험 메시지' in console.getvalue())
                wait_for(lambda: relay.snapshot('repeated')[0].get('repeated', 0) >= 1)
                wait_for(lambda: not client.transport.get_peer(client.server).unacked)
                assert console.getvalue().count('장애 시험 메시지') == 1
                assert relay.snapshot('dropped')[0]['dropped'] >= 1
                assert server.send_message('서버 응답')
                wait_for(lambda: replies == ['서버 응답'])
            finally:
                client.shutdown()
                relay.close()
                server.shutdown()
        print(f'PASS: {direction} {kind} 폐기, 실제 재전송, 중복 출력 방지, 양방향 통신')


if __name__ == '__main__':
    main()

