"""Check the repository's Markdown conventions using only the Python standard library."""

import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENT = r"\bN?FR-\d{2}\b"
MACHINES = {
    "Workflow": ("CREATED", {"COMPLETED", "FAILED", "CANCELLED"}),
    "Logical task": ("PENDING", {"SUCCEEDED", "FAILED", "CANCELLED", "SKIPPED"}),
    "Execution attempt": ("RUNNING", {"SUCCEEDED", "FAILED", "TIMED_OUT", "LOST", "CANCELLED"}),
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def check_markdown() -> None:
    paths = (
        subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.md"],
            cwd=ROOT,
        )
        .decode()
        .split("\0")
    )
    files = {(ROOT / name).resolve() for name in paths if name}
    screenshots = {
        p.resolve()
        for p in (ROOT / "docs/screenshots").glob("*.png")
        if p.is_file() and not p.is_symlink()
    }
    links = examples = 0
    for path in sorted(files):
        source = path.read_text(encoding="utf-8")
        for body in re.findall(r"^```json\n(.*?)^```$", source, re.M | re.S):
            json.loads(body)
            examples += 1
        require(source.count("```") % 2 == 0, f"{path}: unclosed code fence")
        for destination in re.findall(r"\[[^\]\n]*\]\(([^)\s]+)\)", source):
            url = urlsplit(destination)
            if url.scheme or not url.path:
                continue
            target = (path.parent / unquote(url.path)).resolve()
            require(
                (target in files or target in screenshots) and target.is_file(),
                f"{path}: broken link {destination}",
            )
            links += 1
    print(f"{len(files)} Markdown files, {links} relative file links, {examples} JSON examples")


def check_coverage() -> None:
    requirements = (ROOT / "docs/REQUIREMENTS.md").read_text(encoding="utf-8")
    roadmap = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")
    rows = re.findall(rf"^\| ({REQUIREMENT}) \| P(\d+) \|", requirements, re.M)
    owners = dict(rows)
    require(len(owners) == len(rows) > 0, "Missing or duplicate requirement rows")
    require(set(owners) == set(re.findall(REQUIREMENT, requirements)), "Unassigned requirement")

    entries = re.split(r"^## Phase (\d+) .*?$", roadmap, flags=re.M)
    require(entries[1::2] == list("0123456789"), "Expected roadmap phases 0 through 9")
    mapped = {}
    for phase, body in zip(entries[1::2], entries[2::2], strict=True):
        for field in ("Objective", "Dependencies", "Tasks", "Tests", "Acceptance", "Exit"):
            require(f"**{field}**" in body, f"Phase {phase} missing {field}")
        objective = next(line for line in body.splitlines() if "**Objective**" in line)
        for key in re.findall(REQUIREMENT, objective):
            require(key not in mapped, f"Duplicate roadmap owner for {key}")
            mapped[key] = phase
    require(mapped == owners, f"Roadmap mismatch: {mapped.items() ^ owners.items()}")
    print(f"{len(owners)} requirements mapped to 10 roadmap phases")


def reachable(start: str, edges: set[tuple[str, str]]) -> set[str]:
    seen = {start}
    while True:
        expanded = seen | {end for begin, end in edges if begin in seen}
        if expanded == seen:
            return seen
        seen = expanded


def check_lifecycle() -> None:
    source = (ROOT / "docs/WORKFLOW_LIFECYCLE.md").read_text(encoding="utf-8")
    for heading, (initial, terminal) in MACHINES.items():
        section = source.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
        rows = re.findall(r"^\| ([A-Z_]+) \| ([A-Z_]+) \|", section, re.M)
        edges = set(rows)
        require(len(edges) == len(rows) > 0, f"{heading}: missing or duplicate transitions")
        starts, ends = ({row[i] for row in edges} for i in range(2))
        states = starts | ends
        require(ends - starts == terminal, f"{heading}: terminal states changed")
        require(reachable(initial, edges) == states, f"{heading}: unreachable state")
        for state in starts:
            require(bool(reachable(state, edges) & terminal), f"{heading}: trapped in {state}")
        print(f"{heading}: {len(states)} reachable states, {len(edges)} transitions")


if __name__ == "__main__":
    check_markdown()
    check_coverage()
    check_lifecycle()
