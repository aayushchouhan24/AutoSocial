"""Anonymous Twitch IRC reader: one websocket, many channels, live message callbacks."""
import asyncio
import random
import time

import websockets

from .events import log

IRC_URL = "wss://irc-ws.chat.twitch.tv:443"


def _parse(line: str):
    tags = {}
    if line.startswith("@"):
        raw, line = line[1:].split(" ", 1)
        for kv in raw.split(";"):
            k, _, v = kv.partition("=")
            tags[k] = v
    prefix = ""
    if line.startswith(":"):
        prefix, line = line[1:].split(" ", 1)
    trailing = None
    if " :" in line:
        line, trailing = line.split(" :", 1)
    parts = line.split()
    return tags, prefix, parts, trailing


class ChatClient:
    def __init__(self, on_message, on_event=None):
        self.on_message = on_message      # (channel, ts, user, text, tags)
        self.on_event = on_event          # (channel, ts, kind, tags)
        self.channels: set[str] = set()
        self._ws = None
        self.connected = False

    async def run(self):
        backoff = 2
        while True:
            try:
                async with websockets.connect(IRC_URL, ping_interval=60, max_size=2 ** 22) as ws:
                    self._ws = ws
                    await ws.send("CAP REQ :twitch.tv/tags twitch.tv/commands")
                    await ws.send("PASS SCHMOOPIIE")
                    await ws.send(f"NICK justinfan{random.randint(10000, 99999)}")
                    for ch in list(self.channels):
                        await ws.send(f"JOIN #{ch}")
                        await asyncio.sleep(0.1)
                    self.connected = True
                    backoff = 2
                    log(f"chat connected ({len(self.channels)} channels)")
                    async for frame in ws:
                        for line in frame.split("\r\n"):
                            if line:
                                self._handle(line)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log(f"chat disconnected: {e}", "warn")
            self.connected = False
            self._ws = None
            await asyncio.sleep(backoff)
            backoff = min(60, backoff * 2)

    def _handle(self, line):
        if line.startswith("PING"):
            asyncio.ensure_future(self._send(line.replace("PING", "PONG", 1)))
            return
        try:
            tags, prefix, parts, text = _parse(line)
        except ValueError:
            return
        if not parts:
            return
        cmd = parts[0]
        ch = parts[1][1:].lower() if len(parts) > 1 and parts[1].startswith("#") else None
        ts = int(tags.get("tmi-sent-ts", 0)) / 1000 or time.time()
        if cmd == "PRIVMSG" and ch:
            user = tags.get("display-name") or prefix.split("!")[0]
            if tags.get("bits"):
                self.on_event and self.on_event(ch, ts, "bits", tags)
            self.on_message(ch, ts, user, text or "", tags)
        elif cmd == "USERNOTICE" and ch and self.on_event:
            self.on_event(ch, ts, tags.get("msg-id", "notice"), tags)

    async def _send(self, msg):
        if self._ws:
            try:
                await self._ws.send(msg)
            except Exception:
                pass

    async def join(self, ch):
        ch = ch.lower()
        if ch not in self.channels:
            self.channels.add(ch)
            await self._send(f"JOIN #{ch}")

    async def part(self, ch):
        ch = ch.lower()
        if ch in self.channels:
            self.channels.discard(ch)
            await self._send(f"PART #{ch}")
