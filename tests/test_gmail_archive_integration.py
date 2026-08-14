from __future__ import annotations

from pathlib import Path

import pytest

from experiments.ablation.skill_ab_test import gmail_bridge
from experiments.ablation.skill_ab_test.gmail_adapter import CodexGmailGateway, GmailAdapter


def raw_message(message_id: str, received_at: str, *, attachment: bool = False) -> dict:
    return {
        "message_id": message_id,
        "thread_id": "gmail-thread-1",
        "sender": "requester@example.com",
        "recipients": ["owner@example.com"],
        "subject": "Project Gmail",
        "body": f"Body for {message_id}",
        "received_at": received_at,
        "attachments": ["quote.pdf"] if attachment else [],
    }


def test_codex_gmail_gateway_maps_and_sorts_complete_thread() -> None:
    gateway = CodexGmailGateway(
        lambda thread_id: [
            raw_message("msg-2", "2026-08-08T10:00:00+09:00"),
            raw_message("msg-1", "2026-08-07T09:00:00+09:00", attachment=True),
        ]
    )
    thread = GmailAdapter(gateway).fetch_normalized_thread("gmail-thread-1")

    assert thread.source_type == "gmail_mcp"
    assert [message.message_id for message in thread.messages] == ["msg-1", "msg-2"]
    assert thread.messages[0].attachments[0].file_name == "quote.pdf"


def test_codex_gmail_gateway_rejects_missing_timestamp() -> None:
    raw = raw_message("msg-1", "")
    with pytest.raises(ValueError, match="timestamp"):
        GmailAdapter(CodexGmailGateway(lambda thread_id: [raw])).fetch_normalized_thread(
            "gmail-thread-1"
        )


def test_codex_gmail_gateway_rejects_mixed_threads() -> None:
    raw = raw_message("msg-1", "2026-08-07T09:00:00+09:00")
    raw["thread_id"] = "different-thread"
    with pytest.raises(ValueError, match="different thread ID"):
        GmailAdapter(CodexGmailGateway(lambda thread_id: [raw])).fetch_normalized_thread(
            "gmail-thread-1"
        )


def test_fetch_gmail_thread_uses_detailed_schema(monkeypatch) -> None:
    captured = {}

    def fake_runner(prompt: str, timeout: int, schema_path: Path):
        captured.update(prompt=prompt, timeout=timeout, schema_path=schema_path)
        return [raw_message("msg-1", "2026-08-07T09:00:00+09:00")]

    monkeypatch.setattr(gmail_bridge, "_run_read_only_snapshot", fake_runner)
    result = gmail_bridge.fetch_gmail_thread("gmail-thread-1", timeout=12)

    assert result[0]["message_id"] == "msg-1"
    assert "Read the complete Gmail thread" in captured["prompt"]
    assert captured["schema_path"] == gmail_bridge.THREAD_SCHEMA_PATH


def test_fetch_gmail_snapshot_requests_metadata_only(monkeypatch) -> None:
    captured = {}

    def fake_runner(prompt: str, timeout: int, schema_path: Path):
        captured.update(prompt=prompt, timeout=timeout, schema_path=schema_path)
        return [
            {
                "message_id": "msg-1",
                "thread_id": "gmail-thread-1",
                "sender": "requester@example.com",
                "subject": "Project Gmail",
                "received_at": "2026-08-07T09:00:00+09:00",
            }
        ]

    monkeypatch.setattr(gmail_bridge, "_run_read_only_snapshot", fake_runner)
    result = gmail_bridge.fetch_gmail_snapshot("in:inbox", timeout=9)

    assert result[0]["message_id"] == "msg-1"
    assert "Do not read or return message bodies" in captured["prompt"]
    assert captured["schema_path"] == gmail_bridge.MESSAGE_LIST_SCHEMA_PATH


def test_read_only_runner_uses_resolved_codex_binary(monkeypatch) -> None:
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.write_text('{"emails": []}', encoding="utf-8")
        return type("Completed", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(gmail_bridge, "resolve_codex_binary", lambda: "/custom/codex")
    monkeypatch.setattr(gmail_bridge.subprocess, "run", fake_run)
    result = gmail_bridge._run_read_only_snapshot(
        "prompt", 10, gmail_bridge.MESSAGE_LIST_SCHEMA_PATH
    )

    assert result == []
    assert captured["command"][0] == "/custom/codex"


def test_gmail_performance_logs(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        gmail_bridge,
        "_run_read_only_snapshot",
        lambda prompt, timeout, schema_path: [],
    )
    clock = iter([10.0, 12.5])
    monkeypatch.setattr(gmail_bridge.time, "perf_counter", lambda: next(clock))

    gmail_bridge.fetch_gmail_snapshot("in:inbox")

    assert "[Gmail Performance] snapshot fetch: 2.5s" in capsys.readouterr().out
