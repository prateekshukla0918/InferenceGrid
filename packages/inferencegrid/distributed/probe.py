"""Test-only subprocess barriers around the production worker loop."""

import asyncio
import json
import signal
import sys

from apps.worker.main import WorkerProcess
from inferencegrid.config import ClusterSettings


class Probe(WorkerProcess):
    hold: str
    release: asyncio.Event

    async def checkpoint(self, stage: str) -> None:
        if stage == self.hold:
            self.hold = ""
            print(json.dumps({"event": "barrier", "stage": stage}), flush=True)
            await self.release.wait()
        if stage == "executing":
            await asyncio.sleep(0.05)

    async def run(self) -> None:
        self.hold = sys.argv[2]
        self.release = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGUSR1, self.release.set)
        await super().run()


if __name__ == "__main__":
    cfg = ClusterSettings()
    if cfg.env != "test":
        raise SystemExit("Use a test namespace")
    asyncio.run(Probe(cfg, sys.argv[1]).run())
