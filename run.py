"""Start everything: recorders, chat, live detector, AI pipeline, scheduler and the web panel."""
import asyncio
import sys

import uvicorn

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from autosocial import events
from autosocial.config import HOST, PORT
from autosocial.server import app, director, editor, manager, scheduler


async def main():
    events.bind_loop(asyncio.get_running_loop())
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning"))
    events.log(f"panel: http://{HOST}:{PORT}")
    await asyncio.gather(server.serve(), manager.start(), scheduler.run(), director.run(), editor.run())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        for r in list(manager.recorders.values()):
            r.stop()
