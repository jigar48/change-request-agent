"""How Claude is set up. These tests make no API calls."""

import asyncio

import pytest
from pydantic import ValidationError

from agent import cli
from agent.brain import BrainError, Understanding
from agent.claude import ClaudeBrain, as_data, editing_tools
from agent.editor import Editor


def test_claude_gets_no_built_in_tools_and_no_personal_settings(tmp_path):
    options = ClaudeBrain("test-key", "test-model", tmp_path / "claude").options()
    assert options.tools == []
    assert options.permission_mode == "dontAsk"
    assert options.setting_sources == []
    assert options.strict_mcp_config is True
    assert options.env["CLAUDE_CONFIG_DIR"].startswith(str(tmp_path))
    assert options.max_turns and options.max_budget_usd


def test_editing_tools_report_refused_paths_as_errors(live):
    tools = {tool.name: tool for tool in editing_tools(Editor(live))}
    assert set(tools) == {"list_files", "read_file", "replace_text"}
    result = asyncio.run(
        tools["replace_text"].handler({"path": "app/main.py", "old": "import", "new": "x"})
    )
    assert result["is_error"] is True


def test_client_message_cannot_close_its_own_tag():
    first, second = as_data("hello"), as_data("hello")
    assert first != second


def test_question_and_refusal_need_a_reply():
    for decision in ("question", "refuse"):
        with pytest.raises(ValidationError):
            Understanding(decision=decision, summary="x", reply=" ")


def test_real_mode_without_a_key_stops(monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda path: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(BrainError, match="ANTHROPIC_API_KEY"):
        cli.make_brain("claude")
