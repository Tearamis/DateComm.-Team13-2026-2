"""Application messages carried by the existing reliable CHAT packets."""
import json

PREFIX = '@chat1:'
CHUNK = 540
TEXT_LIMIT = 600


def pack(kind, **fields):
    return PREFIX + json.dumps(dict(kind=kind, **fields), ensure_ascii=False, separators=(',', ':'))


def unpack(message):
    if not message.startswith(PREFIX):
        return None
    try:
        frame = json.loads(message[len(PREFIX):])
    except ValueError:
        return {}
    return frame if isinstance(frame, dict) else {}


def valid_name(name, length):
    return isinstance(name, str) and 0 < len(name) <= length and name.isprintable() and bool(name.strip())

