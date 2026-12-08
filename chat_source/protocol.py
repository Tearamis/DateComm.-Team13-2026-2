"""UDP 채팅에서 공통으로 사용하는 자체 패킷 형식."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json
from typing import Any
import zlib

PROTOCOL_VERSION = 1
MAX_DATAGRAM = 4096
HEARTBEAT_INTERVAL = 20.0
HEARTBEAT_MISSES = 3
MAX_MESSAGE_BYTES = 1024  # 업로드된 스켈레톤 기준 (UTF-8 바이트)


class Kind:
    HELLO = "HELLO"
    HELLO_OK = "HELLO_OK"
    HEARTBEAT = "HEARTBEAT"
    HEARTBEAT_ACK = "HEARTBEAT_ACK"
    CHAT = "CHAT"
    BUSY = "BUSY"

    SYN = "SYN"
    SYN_ACK = "SYN_ACK"
    ACK = "ACK"
    FIN = "FIN"
    FIN_ACK = "FIN_ACK"


@dataclass(slots=True)
class Packet:
    kind: str
    message: str = ""
    version: int = PROTOCOL_VERSION
    seq: int | None = None
    ack: int | None = None
    flags: list[str] = field(default_factory=list)
    window: int | None = None
    checksum: int | None = None
    data_length: int | None = None


class ProtocolError(ValueError):
    """유효하지 않은 프로토콜 패킷."""


def encode_packet(packet: Packet) -> bytes:
    raw = json.dumps(asdict(packet), ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw) > MAX_DATAGRAM:
        raise ProtocolError("UDP 패킷 크기 제한 초과")
    return raw


def decode_packet(raw: bytes) -> Packet:
    if not raw or len(raw) > MAX_DATAGRAM:
        raise ProtocolError("빈 패킷 또는 최대 크기 초과")
    try:
        data: Any = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError("잘못된 UTF-8/JSON 패킷") from exc

    if not isinstance(data, dict) or data.get("version") != PROTOCOL_VERSION:
        raise ProtocolError("패킷 구조 또는 버전 오류")
    if not isinstance(data.get("kind"), str) or not data["kind"]:
        raise ProtocolError("잘못된 패킷 종류")
    if not isinstance(data.get("message", ""), str):
        raise ProtocolError("message는 문자열이어야 함")

    for name in ("seq", "ack", "window", "checksum", "data_length"):
        value = data.get(name)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
            raise ProtocolError(f"{name} 필드 오류")

    flags = data.get("flags", [])
    if not isinstance(flags, list) or not all(isinstance(flag, str) for flag in flags):
        raise ProtocolError("flags 필드 오류")

    return Packet(
        kind=data["kind"],
        message=data.get("message", ""),
        version=PROTOCOL_VERSION,
        seq=data.get("seq"),
        ack=data.get("ack"),
        flags=flags,
        window=data.get("window"),
        checksum=data.get("checksum"),
        data_length=data.get("data_length"),
    )


def calculate_checksum(packet: Packet) -> int:
    """checksum 필드를 제외한 패킷 내용의 CRC32를 계산한다."""
    unsigned = replace(packet, checksum=None)
    return zlib.crc32(encode_packet(unsigned)) & 0xFFFFFFFF


def with_checksum(packet: Packet) -> Packet:
    packet.checksum = calculate_checksum(packet)
    return packet


def checksum_valid(packet: Packet) -> bool:
    return packet.checksum is not None and packet.checksum == calculate_checksum(packet)


def message_valid(text: str) -> bool:
    return bool(text) and len(text.encode("utf-8")) <= MAX_MESSAGE_BYTES
