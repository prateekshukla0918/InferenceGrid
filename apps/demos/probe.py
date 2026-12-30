"""Test-only subprocess barriers around the production worker loop."""

import asyncio
import json
import resource
import signal
import sys
import time

from inferencegrid.config import ClusterSettings

from apps.worker.main import WorkerProcess


def usage() -> dict[str, float]:
    divisor = 1024**2 if sys.platform == "darwin" else 1024
    return dict(
        cpu_ms=time.process_time() * 1000,
        peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor,
    )


class Probe(WorkerProcess):
    executions = 0
    hold: str
    release: asyncio.Event

    async def checkpoint(self, stage: str) -> None:
        if stage == "executing":
            self.executions += 1
            if self.hold == "second" and self.executions == 2:
                self.hold = stage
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
        asyncio.get_running_loop().add_signal_handler(
            signal.SIGUSR2, lambda: print(json.dumps({"usage": usage()}), flush=True)
        )
        await super().run()


if __name__ == "__main__":
    cfg = ClusterSettings()
    if cfg.env != "test":
        raise SystemExit("Use a test namespace")
    asyncio.run(Probe(cfg, sys.argv[1]).run())
