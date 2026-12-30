"""Cross-vendor review (SPEC §9). This module currently decides whether a run needs one."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from orc.config import ReviewConfig
from orc.gitops import FileChange

ReviewState = Literal["disabled", "skipped", "wanted"]


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    """Whether a finished run needs review, and the rule or reason that settled it."""

    state: ReviewState
    reason: str


def matches_trigger(path: str, pattern: str) -> bool:
    """Match a repository path, or any folder above it, against one glob.

    `**` crosses folders and `*` stays inside one. Folders count, so `**/auth*` covers
    `src/auth/login.py` as well as `auth.py`: a gate that misses risky files is worse than
    one that asks too often.
    """
    parts = path.split("/")
    regex = _glob_regex(pattern)
    return any(regex.fullmatch("/".join(parts[:end])) for end in range(len(parts), 0, -1))


def _glob_regex(pattern: str) -> re.Pattern[str]:
    """Translate a path glob. `PurePath.full_match` does this, but only from Python 3.13."""
    tokens = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    pieces = re.split(r"(\*\*/|\*\*|\*|\?)", pattern)
    # Case-insensitive because macOS file names are: `Auth.py` is as risky as `auth.py`.
    return re.compile("".join(tokens.get(p, re.escape(p)) for p in pieces), re.IGNORECASE)


def decide_review(
    config: ReviewConfig,
    changes: list[FileChange],
    *,
    verified: bool,
    partial: bool,
    override: bool | None = None,
) -> ReviewDecision:
    """Apply both gates: is review on, and does this diff earn it?

    The diff decides, never the prompt (SPEC §2.1). `override` is `--review`/`--no-review`.
    """
    enabled = config.enabled if override is None else override
    if not enabled:
        return ReviewDecision("disabled", "review is off")
    # SPEC-GAP: §9 doesn't cover a failed run. It goes to a person anyway, so spend nothing.
    if not verified:
        return ReviewDecision("skipped", "run not verified")
    if not changes:
        return ReviewDecision("skipped", "no changes")

    for pattern in config.trigger_paths:
        if any(matches_trigger(path, pattern) for change in changes for path in change.paths):
            return ReviewDecision("wanted", pattern)
    if partial and config.trigger_on_partial_verify:
        return ReviewDecision("wanted", "partial verification")
    deleted = sum(change.deleted for change in changes)
    if deleted >= config.trigger_deleted_lines:
        return ReviewDecision("wanted", f"{deleted} deleted lines")
    return ReviewDecision("skipped", "low blast radius")
