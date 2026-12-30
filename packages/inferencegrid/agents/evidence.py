"""A two-file, read-only fixture tool. No repository-selected file or network access."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from uuid import UUID

from inferencegrid.errors import ServiceError
from inferencegrid.protocols.agents import Evidence, Finding, Verdict

FILES = ("service.ini", "dependencies.txt")
ROOT = Path(__file__).parent / "fixture"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_fixture() -> dict[str, bytes]:
    directory = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        result = {}
        for path in FILES:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                meta = os.fstat(stream.fileno())
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > 4096:
                    raise ServiceError(422, "UNSAFE_SOURCE", "Unsupported fixture file.")
                data = stream.read(4097)
                if len(data) > 4096 or b"\x00" in data:
                    raise ServiceError(422, "UNSAFE_SOURCE", "Invalid fixture data.")
                data.decode("utf-8")
                result[path] = data
        return result
    finally:
        os.close(directory)


def snapshot(files: dict[str, bytes]) -> str:
    return digest(json.dumps({k: digest(v) for k, v in files.items()}, sort_keys=True).encode())


def observation(path: str, line: str) -> str | None:
    if path == "service.ini" and (component := re.fullmatch(r"component = ([a-z-]{1,48})", line)):
        return f"Declared component is {component[1]}."
    if path == "dependencies.txt" and (version := re.fullmatch(r"postgresql==([0-9]{1,3})", line)):
        return f"Declared PostgreSQL version is {version[1]}."
    return None


def analyze(files: dict[str, bytes], workflow: UUID) -> list[Finding]:
    results = []
    source = snapshot(files)
    for path, content in files.items():
        for number, line in enumerate(content.decode().splitlines(), 1):
            claim = observation(path, line)
            if claim:
                results.append(
                    Finding(
                        category="observed",
                        claim=claim,
                        evidence=Evidence(
                            workflow_id=workflow,
                            snapshot_id=source,
                            path=path,
                            file_digest=digest(content),
                            start_line=number,
                            end_line=number,
                            excerpt_digest=digest(line.encode()),
                            observation=line,
                        ),
                    )
                )
    return results


def verify(finding: Finding, files: dict[str, bytes], workflow: UUID) -> Verdict:
    ref = finding.evidence
    if ref is None:
        return Verdict(finding_id=finding.id, status="insufficient", reason="No source reference.")
    data = files.get(ref.path)
    if (
        ref.workflow_id == workflow
        and ref.snapshot_id == snapshot(files)
        and data is not None
        and digest(data) == ref.file_digest
        and ref.start_line == ref.end_line
    ):
        lines = data.decode().splitlines()
        if ref.start_line <= len(lines):
            line = lines[ref.start_line - 1]
            if (
                digest(line.encode()) == ref.excerpt_digest
                and line == ref.observation
                and finding.category == "observed"
                and observation(ref.path, line) == finding.claim
            ):
                return Verdict(
                    finding_id=finding.id, status="verified", reason="Source declaration matches."
                )
    return Verdict(
        finding_id=finding.id, status="rejected", reason="Source binding or claim mismatch."
    )
