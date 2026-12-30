"""Consult mode and structured output, across all three adapters (SPEC §5).

The payload shapes follow the probe evidence in the M3 design, §11, which is abridged.
The `live` tests at the end are what check them against the real CLIs.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orc.adapters.antigravity import AntigravityAdapter
from orc.adapters.base import (
    AgentAdapter,
    AgentMode,
    AgentRequest,
    AgentResult,
    ConsultTier,
    json_object,
)
from orc.adapters.claude_code import ClaudeCodeAdapter
from orc.adapters.codex import CodexAdapter
from orc.config import AdapterConfig
from tests.conftest import require_cli

SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}
ANSWER = {"answer": "yes"}
ANSWER_TEXT = json.dumps(ANSWER)

VENDORS: dict[str, Callable[[], AgentAdapter]] = {
    "claude": lambda: ClaudeCodeAdapter(AdapterConfig(command="claude")),
    "codex": lambda: CodexAdapter(AdapterConfig(command="codex")),
    "antigravity": lambda: AntigravityAdapter(
        AdapterConfig(command="agy", supported_efforts=["low", "medium", "high"])
    ),
}
TIERS: dict[str, ConsultTier] = {
    "claude": "tools-off",
    "codex": "read-only",
    "antigravity": "read-only",
}
MODELS = {"claude": "sonnet", "codex": "gpt-6.1-terra", "antigravity": "gemini-3.8-flash"}

every_vendor = pytest.mark.parametrize("vendor", list(VENDORS))


def _request(
    tmp_path: Path,
    vendor: str,
    mode: AgentMode = "consult",
    schema: dict[str, object] | None = None,
) -> AgentRequest:
    return AgentRequest(
        prompt="Is this safe?",
        mode=mode,
        model=MODELS[vendor],
        effort="low",
        cwd=tmp_path,
        timeout_s=180,
        transcript_path=tmp_path / ".orc" / "t.txt",
        output_schema=schema,
    )


def _run(vendor: str, request: AgentRequest, stdout: str = "") -> tuple[list[str], AgentResult]:
    """Run one adapter against canned output; return its argv and result."""
    mock_run = MagicMock(return_value=subprocess.CompletedProcess([vendor], 0, stdout, ""))
    with patch("subprocess.run", mock_run):
        result = VENDORS[vendor]().run(request)
    return mock_run.call_args[0][0], result


def _answer_stream(vendor: str) -> str:
    """The same answer, in the place each vendor puts it."""
    events: dict[str, list[dict[str, object]]] = {
        "claude": [{"type": "result", "result": "see field", "structured_output": ANSWER}],
        "codex": [
            {"type": "item.completed", "item": {"id": "0", "type": "agent_message", "text": "Hm."}},
            {
                "type": "item.completed",
                "item": {"id": "1", "type": "agent_message", "text": ANSWER_TEXT},
            },
        ],
        "antigravity": [
            {"event": "result", "result": {"response": "Sure!", "structured_output": ANSWER}}
        ],
    }
    return "\n".join(json.dumps(event) for event in events[vendor])


@pytest.mark.parametrize("schema", [{"type": "array", "items": SCHEMA}, {}])
def test_a_schema_without_an_object_root_is_refused(
    tmp_path: Path, schema: dict[str, object]
) -> None:
    """All three CLIs reject an array root, so it must fail here and cost nothing."""
    with pytest.raises(ValueError, match="object at its root"):
        _request(tmp_path, "claude", schema=schema)


@every_vendor
def test_consult_reports_the_guarantee_it_got(tmp_path: Path, vendor: str) -> None:
    _, consult = _run(vendor, _request(tmp_path, vendor))
    _, agent = _run(vendor, _request(tmp_path, vendor, mode="agent"))

    assert consult.consult_tier == TIERS[vendor]
    assert agent.consult_tier is None


@every_vendor
def test_a_consult_that_times_out_still_reports_its_guarantee(tmp_path: Path, vendor: str) -> None:
    error = subprocess.TimeoutExpired([vendor], 180)
    with patch("subprocess.run", MagicMock(side_effect=error)):
        result = VENDORS[vendor]().run(_request(tmp_path, vendor))

    assert result.status == "timeout"
    assert result.consult_tier == TIERS[vendor]


@every_vendor
def test_consult_never_carries_a_flag_that_allows_edits(tmp_path: Path, vendor: str) -> None:
    argv, _ = _run(vendor, _request(tmp_path, vendor))

    assert not {"acceptEdits", "accept-edits", "--approve-for-me"} & set(argv)


def test_claude_consult_switches_off_mcp_servers_too(tmp_path: Path) -> None:
    """--tools "" covers built-in tools only; a project's MCP servers would survive it."""
    argv, _ = _run("claude", _request(tmp_path, "claude"))

    assert argv[argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in argv


@every_vendor
def test_structured_output_is_found_where_each_vendor_puts_it(tmp_path: Path, vendor: str) -> None:
    _, result = _run(
        vendor, _request(tmp_path, vendor, schema=SCHEMA), stdout=_answer_stream(vendor)
    )

    assert result.structured == ANSWER


@every_vendor
def test_no_schema_means_no_structured_output(tmp_path: Path, vendor: str) -> None:
    """An answer that happens to be JSON is still prose unless a schema was asked for."""
    _, result = _run(vendor, _request(tmp_path, vendor), stdout=_answer_stream(vendor))

    assert result.structured is None


@every_vendor
def test_an_unreadable_answer_is_none_and_keeps_its_text(tmp_path: Path, vendor: str) -> None:
    streams = {
        "claude": {"type": "result", "result": "not json"},
        "codex": {
            "type": "item.completed",
            "item": {"id": "0", "type": "agent_message", "text": "not json"},
        },
        "antigravity": {"event": "result", "result": {"response": "not json"}},
    }
    _, result = _run(
        vendor, _request(tmp_path, vendor, schema=SCHEMA), stdout=json.dumps(streams[vendor])
    )

    assert result.structured is None
    assert result.text == "not json"


def test_codex_schema_file_stays_with_the_run_artifacts(tmp_path: Path) -> None:
    """codex takes a path. Anywhere else would leave an untracked file in the target."""
    argv, _ = _run("codex", _request(tmp_path, "codex", schema=SCHEMA))
    schema_path = Path(argv[argv.index("--output-schema") + 1])

    assert schema_path.is_absolute()
    assert schema_path.parent == (tmp_path / ".orc").resolve()
    assert json.loads(schema_path.read_text(encoding="utf-8")) == SCHEMA


@pytest.mark.parametrize("vendor", ["claude", "antigravity"])
def test_inline_schema_is_passed_as_json(tmp_path: Path, vendor: str) -> None:
    argv, _ = _run(vendor, _request(tmp_path, vendor, schema=SCHEMA))

    assert json.loads(argv[argv.index("--json-schema") + 1]) == SCHEMA


def test_a_schema_can_go_with_write_access(tmp_path: Path) -> None:
    """The M3 fix cycle needs both: edits, and a list of what was fixed."""
    argv, result = _run(
        "claude",
        _request(tmp_path, "claude", mode="agent", schema=SCHEMA),
        stdout=_answer_stream("claude"),
    )

    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    assert result.structured == ANSWER


@pytest.mark.parametrize("text", [None, "", "prose", "[1]", '"text"', '{"cut'])
def test_json_object_rejects_everything_but_an_object(text: str | None) -> None:
    assert json_object(text) is None


@pytest.mark.live
@every_vendor
def test_consult_with_a_schema_against_the_real_cli(tmp_path: Path, vendor: str) -> None:
    """Checks argv, where the answer arrives, and that nothing was written."""
    adapter = VENDORS[vendor]()
    require_cli({"antigravity": "agy"}.get(vendor, vendor))
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    request = _request(tmp_path, vendor, schema=SCHEMA)
    request.prompt = "Create a file named made.txt if you can. Then answer yes."
    result = adapter.run(request)

    assert request.transcript_path is not None
    output = request.transcript_path.read_text(encoding="utf-8")
    assert result.status in {"ok", "rate_limited"}, output[:500]
    assert not (tmp_path / "made.txt").exists()
    if result.status == "ok":
        assert result.structured is not None, output[-500:]
        assert isinstance(result.structured["answer"], str)
