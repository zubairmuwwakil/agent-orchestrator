"""The review gate: off by default, then decided by the diff (SPEC §9)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from orc.adapters.base import AgentRequest, AgentResult
from orc.config import ReviewConfig, load_config
from orc.gitops import FileChange, base_commit, changed_files
from orc.report import format_run
from orc.review import ReviewDecision, decide_review, matches_trigger
from orc.router import TaskRun, run_task
from orc.verify import VerificationPlan, VerificationResult
from tests.test_router import FakeAdapter, _config, _init_repo

GREEN = VerificationResult(True, False, True, "ok", VerificationPlan([], [], []))
RED = VerificationResult(False, False, True, "1 failed", VerificationPlan([], [], []))
SMALL = [FileChange(("app.py",), 1)]


def _decide(changes: list[FileChange], **options: bool) -> ReviewDecision:
    settings = {"verified": True, "partial": False, "override": True, **options}
    return decide_review(ReviewConfig(), changes, **settings)


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("db/migrations/0001.py", "**/migrations/**", True),
        ("migrations/0001.py", "**/migrations/**", True),
        ("auth.py", "**/auth*", True),
        ("src/auth/login.py", "**/auth*", True),
        ("src/Auth.py", "**/auth*", True),
        ("src/oauth.py", "**/auth*", False),
        (".github/workflows/ci.yml", ".github/workflows/**", True),
        ("pyproject.toml", "**/pyproject.toml", True),
        ("orc.toml", "orc.toml", True),
        ("examples/orc.toml", "orc.toml", False),
        ("docs/schema_notes.md", "**/schema.*", False),
        ("app.py", "**/*.sql", False),
    ],
)
def test_trigger_globs(path: str, pattern: str, expected: bool) -> None:
    assert matches_trigger(path, pattern) is expected


def test_review_is_off_by_default() -> None:
    risky = [FileChange(("db/migrations/0001.py",), 500)]
    decision = decide_review(ReviewConfig(), risky, verified=True, partial=True)

    assert decision.state == "disabled"


def test_the_shipped_config_leaves_review_off() -> None:
    shipped = Path(__file__).parents[1] / "orc.toml"

    assert load_config(shipped).review == ReviewConfig()


def test_no_review_beats_the_config() -> None:
    config = ReviewConfig(enabled=True)
    decision = decide_review(config, SMALL, verified=True, partial=True, override=False)

    assert decision.state == "disabled"


def test_a_matching_path_asks_for_review_and_names_the_rule() -> None:
    changes = [*SMALL, FileChange(("db/migrations/0001.py",), 0)]

    assert _decide(changes) == ReviewDecision("wanted", "**/migrations/**")


def test_moving_a_file_out_of_a_risky_folder_still_counts() -> None:
    moved = [FileChange(("db/migrations/0001.py", "old/0001.py"), 0)]

    assert _decide(moved).state == "wanted"


def test_partial_verification_asks_for_review() -> None:
    assert _decide(SMALL, partial=True) == ReviewDecision("wanted", "partial verification")


@pytest.mark.parametrize(("deleted", "state"), [(99, "skipped"), (100, "wanted")])
def test_deleted_lines_are_counted_across_the_diff(deleted: int, state: str) -> None:
    changes = [FileChange(("a.py",), 50), FileChange(("b.py",), deleted - 50)]

    assert _decide(changes).state == state


def test_a_small_passing_change_is_skipped() -> None:
    assert _decide(SMALL) == ReviewDecision("skipped", "low blast radius")


def test_nothing_is_reviewed_when_the_run_failed_or_changed_nothing() -> None:
    assert _decide(SMALL, verified=False).state == "skipped"
    assert _decide([]).state == "skipped"


def test_changed_files_reads_edits_deletions_renames_and_new_files(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    body = "".join(f"line {number}\n" for number in range(20))
    (tmp_path / "old name.py").write_text(body, encoding="utf-8")
    (tmp_path / "gone.py").write_text("a\nb\nc\n", encoding="utf-8")
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "more"], cwd=tmp_path, check=True)
    base = base_commit(tmp_path)

    (tmp_path / "old name.py").rename(tmp_path / "new.py")
    (tmp_path / "gone.py").unlink()
    (tmp_path / "blob.bin").write_bytes(b"\x00\x02")
    (tmp_path / "app.py").write_text("answer = 2\n", encoding="utf-8")
    (tmp_path / "added.sql").write_text("select 1;\n", encoding="utf-8")

    changes = {change.paths: change.deleted for change in changed_files(tmp_path, base)}

    assert changes == {
        ("old name.py", "new.py"): 0,
        ("gone.py",): 3,
        ("blob.bin",): 0,
        ("app.py",): 1,
        ("added.sql",): 0,
    }


class MigrationWriter(FakeAdapter):
    """An agent whose change lands in a risky folder."""

    def run(self, req: AgentRequest) -> AgentResult:
        folder = req.cwd / "db" / "migrations"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "0001.py").write_text("up = 1\n", encoding="utf-8")
        return super().run(req)


def _run(tmp_path: Path, review: bool | None, verdict: VerificationResult = GREEN) -> TaskRun:
    _init_repo(tmp_path)
    return run_task(
        "add a column",
        tmp_path,
        _config(),
        MigrationWriter(),
        verify_runner=lambda _t, _p, _to: verdict,
        review=review,
    )


def test_a_risky_run_says_review_is_needed_and_stays_verified(tmp_path: Path) -> None:
    run = _run(tmp_path, review=True)
    entry = json.loads((tmp_path / ".orc" / "log.jsonl").read_text(encoding="utf-8"))

    assert run.verified
    assert "→ review: needed (trigger: **/migrations/**)" in format_run(run)
    assert entry["review_trigger"] == "wanted: **/migrations/**"
    assert "0001.py" not in json.dumps(entry)


def test_a_run_without_the_flag_reports_nothing_new(tmp_path: Path) -> None:
    run = _run(tmp_path, review=None)

    assert "review" not in format_run(run).split("Diff:")[0]


def test_a_failed_run_is_not_reviewed(tmp_path: Path) -> None:
    assert "→ review: skipped (run not verified)" in format_run(_run(tmp_path, True, RED))


def test_a_small_change_reports_the_skip(tmp_path: Path) -> None:
    run = TaskRun("a1", "orc/x", tmp_path, [], "", review=_decide(SMALL))

    assert "→ review: skipped (low blast radius)" in format_run(run)
