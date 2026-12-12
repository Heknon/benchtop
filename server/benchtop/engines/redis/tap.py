"""The command tap: a TCP proxy in front of every client-facing Redis port.

Learner code, Sentinel and replicas all reach a node through its tap. The tap
forwards bytes unchanged and, on the side, parses the RESP stream to record
each command a client sent: when, on which connection, in which round trip
(several commands sent before any reply came back form one round trip, which
is how a pipeline looks on the wire), how long the reply took and whether it
was an error.

Connections that belong to Redis itself (a replica's PSYNC link, Sentinel's
monitoring links) are *internal*: they are not shown to the learner, and the
lab's network faults treat them separately, so "cut the primary off from its
replicas and Sentinels" leaves the learner's own connection working, which is
exactly how a split brain happens.

Faults (all reversible): ``delay_ms`` on client traffic, ``internal_delay_ms``
on internal traffic (replication lag, a slow WAN), ``isolated`` (internal
connections dropped and refused), ``cut`` (every connection dropped and
refused: the node is unreachable), and ``hold`` rules: the next N commands
matching a name are forwarded and executed, but their replies (and everything
after them on that connection) are held back for a while. That is what a
client sees when a server stalls right after executing a write, and it lets an
experiment hit "the moment of the INCR" instead of a wall-clock guess.
"""

from __future__ import annotations

import asyncio
import collections
import itertools
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from .resp import Push, RespError, parse_one, text

log = logging.getLogger("benchtop.redis.tap")

INTERNAL_CMDS = {"PSYNC", "SYNC", "REPLCONF"}
SUBSCRIBE_CMDS = {"SUBSCRIBE", "PSUBSCRIBE", "SSUBSCRIBE", "UNSUBSCRIBE", "PUNSUBSCRIBE", "SUNSUBSCRIBE"}
PUSH_KINDS = {b"message", b"pmessage", b"smessage"}
PRELUDE = {"AUTH", "PING", "HELLO", "CLIENT|SETNAME", "CLIENT|SETINFO"}
HANDSHAKE = {"HELLO", "AUTH", "CLIENT|SETINFO", "CLIENT|MAINT_NOTIFICATIONS", "CLIENT|SETNAME", "SELECT", "READONLY", "COMMAND|DOCS"}
_conn_ids = itertools.count(1)


def summarize_args(argv: list) -> list[str]:
    """The first arguments of a command, shortened, with passwords masked."""
    args = [text(a) for a in argv[1:6]]
    name = text(argv[0]).upper() if argv else ""
    secret: set[int] = set()
    if name == "AUTH" and args:
        secret.add(len(argv) - 2)
    elif name == "HELLO":
        secret |= {i + 2 for i, a in enumerate(args) if a.upper() == "AUTH"}
    elif name == "ACL":
        secret |= {i for i, a in enumerate(args) if a[:1] in (">", "#")}
    elif name == "CONFIG" and len(args) > 1 and args[1].lower() in ("requirepass", "masterauth"):
        secret.add(2)
    return [("***" if i in secret else s if len(s) <= 60 else s[:57] + "...") for i, s in enumerate(args[:4])]


@dataclass
class Conn:
    id: int
    peer: str
    node: str
    opened: float = field(default_factory=time.time)
    closed: float | None = None
    internal: bool = False
    name: str = ""
    lib: str = ""
    commands: int = 0
    batches: int = 0
    pending: collections.deque = field(default_factory=collections.deque)
    subscribed: bool = False
    tasks: list = field(default_factory=list)
    writers: list = field(default_factory=list)
    # Records held until we know whose connection this is: replicas and Sentinels open
    # with AUTH and PING too, before the command that gives them away.
    prelude: list = field(default_factory=list)
    decided: bool = False
    hold_until: float = 0.0


class Front:
    """One node's tap: listens on ``port`` and forwards to ``target_port`` on localhost."""

    def __init__(self, node: str, bind: str, port: int, target_port: int, on_record: Callable[[dict], None], on_conn: Callable[[Conn, str], None] | None = None):
        self.node, self.bind, self.port, self.target_port = node, bind, port, target_port
        self.on_record, self.on_conn = on_record, on_conn
        self.server: asyncio.base_events.Server | None = None
        self.conns: dict[int, Conn] = {}
        self.delay_ms = 0.0
        self.internal_delay_ms = 0.0
        self.isolated = False
        self.cut = False
        self.holds: list[dict] = []  # {"cmd": "INCRBY", "ms": 600, "left": 1}

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._accept, self.bind, self.port, reuse_address=True)

    async def close(self) -> None:
        if self.server:
            self.server.close()
        for c in list(self.conns.values()):
            self._drop(c)
        if self.server:
            try:
                await asyncio.wait_for(self.server.wait_closed(), 2)
            except (asyncio.TimeoutError, Exception):
                pass

    # ---- faults
    def set_cut(self, on: bool) -> None:
        self.cut = on
        if on:
            for c in list(self.conns.values()):
                self._drop(c)

    def set_isolated(self, on: bool) -> None:
        self.isolated = on
        if on:
            for c in list(self.conns.values()):
                if c.internal:
                    self._drop(c)

    def add_hold(self, cmd: str, ms: float, count: int = 1, key: str | None = None, client: str | None = None, skip: int = 0) -> None:
        """Hold the reply to ``count`` matching commands for ``ms`` (the command itself runs at once).

        ``cmd`` is a command name (``INCRBY``, ``CLIENT|SETNAME``) or ``*`` for any command but the
        connection handshake; ``skip`` lets that many matching commands through first.
        """
        self.holds.append({"cmd": cmd.upper(), "ms": float(ms), "left": int(count), "key": key, "client": client, "skip": int(skip)})

    def _drop(self, c: Conn) -> None:
        for w in c.writers:
            try:
                w.transport.abort()
            except Exception:
                pass
        for t in c.tasks:
            t.cancel()

    def _delay(self, c: Conn) -> float:
        return (self.internal_delay_ms if c.internal else self.delay_ms) / 1000.0

    # ---- connections
    async def _accept(self, creader: asyncio.StreamReader, cwriter: asyncio.StreamWriter) -> None:
        peer = cwriter.get_extra_info("peername")
        c = Conn(id=next(_conn_ids), peer=f"{peer[0]}:{peer[1]}" if peer else "?", node=self.node)
        if self.cut:
            cwriter.transport.abort()
            return
        try:
            sreader, swriter = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", self.target_port), 3)
        except (OSError, asyncio.TimeoutError):
            cwriter.transport.abort()  # node down: the client sees a refused/closed connection
            return
        c.writers = [cwriter, swriter]
        self.conns[c.id] = c
        up = asyncio.create_task(self._pump_up(c, creader, swriter))
        down = asyncio.create_task(self._pump_down(c, sreader, cwriter))
        c.tasks = [up, down]
        try:
            await asyncio.wait(c.tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in c.tasks:
                t.cancel()
            for w in c.writers:
                try:
                    w.close()
                except Exception:
                    pass
            c.closed = time.time()
            self.conns.pop(c.id, None)
            # Commands still waiting for a reply when the connection died.
            while c.pending:
                rec = c.pending.popleft()
                rec["err"] = rec.get("err") or "connection closed before a reply"
                self._emit(c, rec)
            if not c.internal and not c.decided and c.prelude and self.on_conn:
                self.on_conn(c, "seen")
            if not c.internal:
                for rec in c.prelude:
                    self._deliver(rec)
            c.prelude.clear()
            if self.on_conn and not c.internal:
                self.on_conn(c, "close")

    async def _forward(self, c: Conn, writer: asyncio.StreamWriter, data: bytes, queue: asyncio.Queue | None) -> None:
        if queue is not None:
            await queue.put((time.monotonic() + self._delay(c), data))
        else:
            writer.write(data)
            await writer.drain()

    async def _delayed_writer(self, queue: asyncio.Queue, writer: asyncio.StreamWriter) -> None:
        while True:
            due, data = await queue.get()
            try:
                wait = due - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                writer.write(data)
                await writer.drain()
            finally:
                queue.task_done()

    async def _flush(self, queue: asyncio.Queue) -> None:
        """Bytes already "on the wire" still arrive after the sender hangs up (as on a real network)."""
        try:
            await asyncio.wait_for(queue.join(), 5)
        except (asyncio.TimeoutError, Exception):
            pass

    async def _pump_up(self, c: Conn, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        buf = b""
        parse = True
        queue: asyncio.Queue = asyncio.Queue(maxsize=4)  # bounded: keep the server's backpressure
        wtask = asyncio.create_task(self._delayed_writer(queue, writer))
        c.tasks.append(wtask)
        while True:
            data = await reader.read(65536)
            if not data:
                await self._flush(queue)
                return
            if parse:
                buf += data
                pos = 0
                try:
                    while True:
                        got = parse_one(buf, pos)
                        if got is None:
                            break
                        argv, pos = got
                        if isinstance(argv, list) and argv:
                            self._command(c, argv)
                except (ValueError, IndexError):
                    parse = False  # not RESP we understand: keep forwarding, stop recording
                buf = buf[pos:]
                if len(buf) > 8 * 1024 * 1024:
                    buf, parse = b"", False
            if c.internal and self.isolated:
                return
            await queue.put((time.monotonic() + self._delay(c), data))

    async def _pump_down(self, c: Conn, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        buf = b""
        parse = True
        queue: asyncio.Queue = asyncio.Queue(maxsize=4)  # bounded: keep the server's backpressure
        wtask = asyncio.create_task(self._delayed_writer(queue, writer))
        c.tasks.append(wtask)
        while True:
            data = await reader.read(65536)
            if not data:
                await self._flush(queue)
                return
            # A replica's replication stream is raw after the first reply: don't parse it.
            if parse and not c.internal:
                buf += data
                pos = 0
                try:
                    while True:
                        got = parse_one(buf, pos)
                        if got is None:
                            break
                        val, pos = got
                        self._reply(c, val)
                except (ValueError, IndexError):
                    parse = False
                buf = buf[pos:]
                if len(buf) > 8 * 1024 * 1024:
                    buf, parse = b"", False
            await queue.put((max(time.monotonic() + self._delay(c), c.hold_until), data))

    # ---- recording
    def _command(self, c: Conn, argv: list) -> None:
        name = text(argv[0]).upper()
        sub = text(argv[1]).upper() if len(argv) > 1 and name in ("CLIENT", "CLUSTER", "CONFIG", "SCRIPT", "FUNCTION", "OBJECT", "MEMORY", "XINFO", "SENTINEL", "COMMAND", "SLOWLOG", "LATENCY", "ACL") else ""
        full = f"{name}|{sub}" if sub else name
        if name in INTERNAL_CMDS:
            c.internal = True
        if full == "CLIENT|SETNAME" and len(argv) > 2:
            c.name = text(argv[2])
            if c.name.startswith("sentinel-"):
                c.internal = True
        if name == "HELLO":
            for i, a in enumerate(argv):
                if text(a).upper() == "SETNAME" and i + 1 < len(argv):
                    c.name = text(argv[i + 1])
                    if c.name.startswith("sentinel-"):
                        c.internal = True
        if full == "CLIENT|SETINFO" and len(argv) > 3 and text(argv[2]).upper() == "LIB-NAME":
            c.lib = text(argv[3])
        if c.internal:
            c.prelude.clear()
            c.decided = True
            if self.isolated:
                self._drop(c)
            return
        if not c.pending:
            c.batches += 1
        c.commands += 1
        rec = {
            "conn": c.id, "node": self.node, "t0": time.time(), "t1": None, "cmd": full, "args": summarize_args(argv),
            "nargs": len(argv) - 1, "batch": c.batches, "err": None, "handshake": full in HANDSHAKE, "client": c.name,
        }
        if name in SUBSCRIBE_CMDS:
            n = max(1, len(argv) - 1)
            rec["_expect"] = n
            c.subscribed = name in ("SUBSCRIBE", "PSUBSCRIBE", "SSUBSCRIBE") or c.subscribed
        for h in self.holds:
            if h["left"] > 0 and (h["cmd"] in (full, name) or (h["cmd"] == "*" and full not in HANDSHAKE)) \
                    and (not h.get("key") or (len(argv) > 1 and text(argv[1]) == h["key"])) \
                    and (not h.get("client") or c.name == h["client"]):
                if h.get("skip", 0) > 0:
                    h["skip"] -= 1
                    continue
                h["left"] -= 1
                c.hold_until = time.monotonic() + h["ms"] / 1000.0
                rec["held_ms"] = h["ms"]
                break
        c.pending.append(rec)

    def _reply(self, c: Conn, val) -> None:
        if isinstance(val, Push):
            return
        if c.subscribed and isinstance(val, list) and val and isinstance(val[0], bytes) and val[0] in PUSH_KINDS:
            return
        if not c.pending:
            return  # a reply we didn't see the command for (e.g. unsubscribe-all extras)
        rec = c.pending[0]
        if "_expect" in rec:
            rec["_expect"] -= 1
            if rec["_expect"] > 0:
                return
            rec.pop("_expect", None)
        c.pending.popleft()
        rec["t1"] = time.time()
        if isinstance(val, RespError):
            rec["err"] = str(val)[:200]
        elif rec["cmd"] == "EXEC" and isinstance(val, list):
            errs = [str(v) for v in val if isinstance(v, RespError)]
            if errs:
                rec["exec_errors"] = errs[:5]
        elif val is None and rec["cmd"] == "EXEC":
            rec["aborted"] = True  # WATCH fired: the transaction did not run
        if isinstance(val, list):
            rec["reply_len"] = len(val)
        elif isinstance(val, bytes):
            rec["reply_bytes"] = len(val)
            if len(val) <= 40:
                rec["reply"] = val.decode(errors="replace")
        elif isinstance(val, (int, float)) or val is None:
            rec["reply"] = val
        self._emit(c, rec)

    def _emit(self, c: Conn, rec: dict) -> None:
        rec.pop("_expect", None)
        if c.internal:
            return
        if not c.decided:
            if rec["cmd"] in PRELUDE:
                c.prelude.append(rec)
                return
            c.decided = True
            if self.on_conn:
                self.on_conn(c, "seen")
            for r in c.prelude:
                self._deliver(r)
            c.prelude.clear()
        self._deliver(rec)

    def _deliver(self, rec: dict) -> None:
        try:
            self.on_record(rec)
        except Exception:
            log.exception("tap record callback failed")
