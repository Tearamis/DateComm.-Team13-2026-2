"""일반 UDP와 자체 신뢰성 UDP의 패킷 손실·지연 비교 (로컬 실제 UDP 소켓).

두 방식 모두 동일한 패킷 손실 확률과 편도 지연 시간 설정을 사용한다.
차이: 신뢰성 UDP에는 제어 패킷(연결/ACK)도 손실과 지연이 적용된다.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import socket
import time
from pathlib import Path

from protocol import Kind, Packet
from reliability import ReliableUDP


def pair():
    a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    a.bind(('127.0.0.1', 0))
    b.bind(('127.0.0.1', 0))
    a.setblocking(False)
    b.setblocking(False)
    return a, b


def _plain_udp(loss: float, delay_ms: int, count: int, seed: int) -> dict:
    a, b = pair()
    try:
        rng = random.Random(seed)
        start = time.perf_counter()
        due = start + delay_ms / 1000.0
        pending = []
        drops = 0
        for n in range(count):
            if rng.random() < loss:
                drops += 1
            else:
                pending.append(str(n).encode('utf-8'))
        # 지연은 각 데이터그램에 같은 편도 지연을 적용한다. 송신자를 블로킹하지 않는다.
        while time.perf_counter() < due:
            time.sleep(0.001)
        for payload in pending:
            a.sendto(payload, b.getsockname())
        seen = set()
        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            try:
                raw, _ = b.recvfrom(4096)
                seen.add(int(raw))
            except BlockingIOError:
                if len(seen) == len(pending):
                    break
                time.sleep(0.001)
        elapsed = time.perf_counter() - start
        return dict(mode='UDP', loss=loss, delay_ms=delay_ms, requested=count,
                    delivered=len(seen), missing_messages=count - len(seen),
                    simulated_drops=drops, retransmissions=0,
                    elapsed_s=round(elapsed, 4), success_pct=round(100 * len(seen) / count, 2),
                    goodput_msg_s=round(len(seen) / max(elapsed, 1e-9), 2),
                    in_order=None, failed_sequences='')
    finally:
        a.close()
        b.close()


def _reliable_udp(loss: float, delay_ms: int, count: int, seed: int) -> dict:
    a, b = pair()
    try:
        tx = ReliableUDP(a, loss_rate=loss, delay_ms=delay_ms, seed=seed)
        rx = ReliableUDP(b, loss_rate=loss, delay_ms=delay_ms, seed=seed + 1)
        ta, tb = a.getsockname(), b.getsockname()
        start = time.perf_counter()
        tx.connect(tb)
        delivered = []

        def pump():
            for sock, transport in ((a, tx), (b, rx)):
                for _ in range(512):
                    try:
                        raw, address = sock.recvfrom(4097)
                    except BlockingIOError:
                        break
                    for pkt in transport.receive(raw, address):
                        if transport is rx and pkt.kind == Kind.CHAT:
                            delivered.append(pkt.message)
            tx.tick()
            rx.tick()

        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and not (tx.is_established(tb) and rx.is_established(ta)):
            pump()
            time.sleep(0.002)
        if not (tx.is_established(tb) and rx.is_established(ta)):
            raise RuntimeError('신뢰성 UDP 연결 설정 실패: 손실/지연 조건을 낮춰 다시 시험하세요.')
        for n in range(count):
            tx.send(Packet(Kind.CHAT, str(n)), tb)
        deadline = time.monotonic() + max(12, count * 0.5)
        while time.monotonic() < deadline:
            pump()
            state = tx.get_peer(tb)
            if len(delivered) == count and not state.unacked and not state.pending_messages:
                break
            if state.failures:
                break
            time.sleep(0.002)
        elapsed = time.perf_counter() - start
        ids = [int(x) for x in delivered]
        state = tx.get_peer(tb)
        return dict(mode='ReliableUDP', loss=loss, delay_ms=delay_ms, requested=count,
                    delivered=len(ids), missing_messages=count - len(ids),
                    simulated_drops=state.stats['simulated_loss'] + rx.get_peer(ta).stats['simulated_loss'],
                    retransmissions=state.stats['retransmitted'],
                    elapsed_s=round(elapsed, 4), success_pct=round(100 * len(ids) / count, 2),
                    goodput_msg_s=round(len(ids) / max(elapsed, 1e-9), 2),
                    in_order=ids == list(range(len(ids))), failed_sequences=str(state.failures))
    finally:
        a.close()
        b.close()


def compare(loss: float, delay_ms: int, count: int, seed: int = 17) -> list[dict]:
    if not 0 <= loss < 1 or count < 1 or delay_ms < 0:
        raise ValueError('loss must be 0.. <1, count >= 1, delay >= 0')
    return [_plain_udp(loss, delay_ms, count, seed), _reliable_udp(loss, delay_ms, count, seed)]


def main():
    parser = argparse.ArgumentParser(description='일반 UDP / 자체 신뢰성 UDP 비교')
    parser.add_argument('--loss', type=float, default=0.1)
    parser.add_argument('--delay-ms', type=int, default=0)
    parser.add_argument('--count', type=int, default=30)
    parser.add_argument('--output', default='experiment_results.csv')
    args = parser.parse_args()
    rows = compare(args.loss, args.delay_ms, args.count)
    path = Path(args.output)
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))
    print('CSV:', path)


if __name__ == '__main__':
    main()
