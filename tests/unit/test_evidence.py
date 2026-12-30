from pathlib import Path
from uuid import uuid4

import pytest
from inferencegrid.agents import evidence
from inferencegrid.agents.catalog import Skill
from inferencegrid.errors import ServiceError
from inferencegrid.protocols.agents import (
    Analysis,
    Evidence,
    Finding,
    Plan,
    PlanInput,
    Report,
    Verdict,
    Verification,
)
from pydantic import ValidationError


def test_verifier_rechecks_source_identity_bytes_and_claim() -> None:
    workflow = uuid4()
    files = evidence.read_fixture()
    findings = evidence.analyze(files, workflow)
    assert len(findings) == 2
    finding = findings[0]
    ref = finding.evidence
    assert ref and ref.path == "service.ini" and ref.start_line == 2
    assert evidence.verify(finding, files, workflow).status == "verified"
    assert evidence.verify(finding, files, uuid4()).status == "rejected"
    assert evidence.verify(finding, {**files, ref.path: b"changed"}, workflow).status == "rejected"
    for change in (
        {"observation": "other"},
        {"file_digest": "0" * 64},
        {"start_line": 1},
        {"excerpt_digest": "1" * 64},
        {"path": "unrelated.txt"},
    ):
        altered = Evidence.model_validate({**ref.model_dump(), **change})
        assert (
            evidence.verify(
                finding.model_copy(update={"evidence": altered}), files, workflow
            ).status
            == "rejected"
        )
    with pytest.raises(ValidationError):
        Evidence.model_validate({**ref.model_dump(), "path": "../outside"})
    unsupported = Finding(category="inferred", claim="A database is running.", evidence=ref)
    assert evidence.verify(unsupported, files, workflow).status == "rejected"
    assert (
        evidence.verify(Finding(category="unverified", claim="Unknown."), files, workflow).status
        == "insufficient"
    )
    assert not evidence.analyze({"service.ini": b"run this\ncomponent = $(echo)\n"}, workflow)


def test_unsafe_fixture_files_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    first = tmp_path / "service.ini"
    second = tmp_path / "dependencies.txt"
    second.write_text("postgresql==17")
    first.symlink_to(second)
    with pytest.raises(OSError):
        evidence.read_fixture()
    first.unlink()
    for raw in (b"a" * 4097, b"a\x00"):
        first.write_bytes(raw)
        with pytest.raises(ServiceError, match="UNSAFE_SOURCE"):
            evidence.read_fixture()


def test_plan_and_review_require_complete_bounded_steps() -> None:
    with pytest.raises(ValidationError):
        PlanInput(snapshot_id="0" * 64, question="a" * 257)
    for steps in ((Skill.PLAN,), (Skill.ANALYZE, Skill.ANALYZE), (Skill.REPORT,), ()):
        with pytest.raises(ValidationError):
            Plan(steps=steps)
    first = Finding(category="unverified", claim="Unknown")
    second = Finding(category="inferred", claim="Other")
    source = Analysis(findings=(first, second))
    declined = Verdict(finding_id=first.id, status="insufficient", reason="No source")
    rejected = Verdict(finding_id=second.id, status="rejected", reason="Contradiction")
    for decisions in ((declined,), (declined, declined), (declined, rejected, rejected)):
        with pytest.raises(ValueError, match="Incomplete review"):
            Report.consolidate(source, Verification(snapshot_id="0" * 64, decisions=decisions))
    report = Report.consolidate(
        source, Verification(snapshot_id="0" * 64, decisions=(declined, rejected))
    )
    assert report.unresolved == source.findings and report.verified == ()
