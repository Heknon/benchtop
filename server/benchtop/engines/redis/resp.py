"""Incremental RESP2/RESP3 parsing for the command tap.

The tap sits between learner code and a Redis node. It never changes a byte;
it only needs to know where each client command and each server reply ends,
so it can pair them up (pipelines included) and record what was sent, how long
it took and whether it failed.

``parse_one(buf, pos)`` returns ``(value, new_pos)`` or ``None`` if the buffer
does not yet hold a whole frame. Values: ``bytes`` for strings, ``int``,
``float``, ``None``, ``list`` for arrays/sets/pushes/maps (maps flattened),
``RespError`` for errors. A push frame (RESP3 ``>``) is returned as ``Push``.
"""

from __future__ import annotations


class Incomplete(Exception):
    pass


class RespError(str):
    """An error reply (``-ERR ...`` or ``!<len>``)."""


class Push(list):
    """A RESP3 out-of-band push (pub/sub message, invalidation)."""


def _line(buf: bytes, pos: int) -> tuple[bytes, int]:
    end = buf.find(b"\r\n", pos)
    if end < 0:
        raise Incomplete
    return buf[pos:end], end + 2


def _parse(buf: bytes, pos: int, depth: int = 0):  # noqa: C901
    if pos >= len(buf):
        raise Incomplete
    if depth > 64:
        raise ValueError("RESP nesting too deep")
    t = buf[pos:pos + 1]
    line, nxt = _line(buf, pos + 1)
    if t == b"+":
        return line, nxt
    if t == b"-":
        return RespError(line.decode(errors="replace")), nxt
    if t == b":":
        return int(line), nxt
    if t == b",":
        try:
            return float(line), nxt
        except ValueError:
            return line, nxt
    if t == b"#":
        return line == b"t", nxt
    if t == b"_":
        return None, nxt
    if t == b"(":
        return int(line), nxt
    if t in (b"$", b"!", b"="):
        n = int(line)
        if n < 0:
            return None, nxt
        if len(buf) < nxt + n + 2:
            raise Incomplete
        data = buf[nxt:nxt + n]
        if t == b"!":
            return RespError(data.decode(errors="replace")), nxt + n + 2
        if t == b"=":
            data = data[4:]  # verbatim: "txt:" prefix
        return data, nxt + n + 2
    if t in (b"*", b"~", b">", b"%", b"|"):
        n = int(line)
        if n < 0:
            return None, nxt
        count = n * 2 if t in (b"%", b"|") else n
        items = []
        p = nxt
        for _ in range(count):
            v, p = _parse(buf, p, depth + 1)
            items.append(v)
        if t == b"|":  # attribute: metadata, then the real value follows
            return _parse(buf, p, depth + 1)
        return (Push(items) if t == b">" else items), p
    # Inline command (telnet style): "PING\r\n"
    return [w for w in (buf[pos:nxt - 2]).split(b" ") if w], nxt


def parse_one(buf: bytes, pos: int = 0):
    try:
        return _parse(buf, pos)
    except Incomplete:
        return None


def text(v) -> str:
    if isinstance(v, bytes):
        return v.decode(errors="replace")
    return str(v)
