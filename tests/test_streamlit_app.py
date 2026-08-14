from __future__ import annotations

import os
import json
from pathlib import Path

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest
from experiments.ablation.skill_ab_test import streamlit_app
from experiments.ablation.skill_ab_test.models import EmailMessage, EmailThread
from experiments.ablation.skill_ab_test.runner import RESULT_FIELDS


APP = (
    Path(__file__).parents[1]
    / "experiments"
    / "ablation"
    / "skill_ab_test"
    / "streamlit_app.py"
)


def _app(tmp_path: Path, monkeypatch) -> tuple[AppTest, Path]:
    workbook = tmp_path / "archive_ab_results.xlsx"
    monkeypatch.setenv("AB_RESULTS_ROOT", str(tmp_path))
    monkeypatch.setenv("AB_RESULTS_WORKBOOK", str(workbook))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    app = app.radio[0].set_value("Development fixtures").run()
    return app, workbook


def _button(app: AppTest, label: str):
    return next(button for button in app.button if button.label == label)


def _write_fake_codex_binary(tmp_path: Path, monkeypatch) -> Path:
    fake_bin = tmp_path / "fake-codex"
    result = json.dumps({field: "ok" for field in RESULT_FIELDS}, ensure_ascii=False)
    fake_bin.write_text(
        "#!/bin/sh\n"
        "output_path=''\n"
        "while [ \"$#\" -gt 0 ]; do\n"
        "  if [ \"$1\" = \"--output-last-message\" ]; then\n"
        "    shift\n"
        "    output_path=\"$1\"\n"
        "    break\n"
        "  fi\n"
        "  shift\n"
        "done\n"
        f"printf '%s' '{result}' > \"$output_path\"\n",
        encoding="utf-8",
    )
    fake_bin.chmod(0o755)
    monkeypatch.setenv("CODEX_BIN", str(fake_bin))
    return fake_bin


def _write_counting_codex_binary(
    tmp_path: Path,
    monkeypatch,
    *,
    fail_thread: bool = False,
) -> tuple[Path, Path]:
    fake_bin = tmp_path / "counting-codex"
    log_path = tmp_path / "codex-calls.log"
    result = json.dumps({field: "ok" for field in RESULT_FIELDS}, ensure_ascii=False)
    list_result = json.dumps(
        {
            "emails": [
                {
                    "message_id": "msg-1",
                    "thread_id": "thread-1",
                    "sender": "sender@example.com",
                    "subject": "견적 검토",
                    "received_at": "2026-08-08T09:00:00+09:00",
                }
            ]
        },
        ensure_ascii=False,
    )
    thread_result = json.dumps(
        {
            "emails": [
                {
                    "message_id": "msg-1",
                    "thread_id": "thread-1",
                    "sender": "sender@example.com",
                    "recipients": ["owner@example.com"],
                    "subject": "견적 검토",
                    "body": "최종 견적 100만원",
                    "received_at": "2026-08-08T09:00:00+09:00",
                    "attachments": [],
                }
            ]
        },
        ensure_ascii=False,
    )
    fake_bin.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        f"log_path = pathlib.Path({str(log_path)!r})\n"
        "args = sys.argv[1:]\n"
        "output = pathlib.Path(args[args.index('--output-last-message') + 1])\n"
        "schema = args[args.index('--output-schema') + 1] if '--output-schema' in args else ''\n"
        "kind = 'list' if schema.endswith('gmail_message_list.schema.json') else "
        "('thread' if schema.endswith('gmail_snapshot.schema.json') else 'ab')\n"
        "with log_path.open('a', encoding='utf-8') as handle: handle.write(kind + '\\n')\n"
        f"fail_thread = {fail_thread!r}\n"
        "if kind == 'thread' and fail_thread:\n"
        "    print('simulated thread fetch failure', file=sys.stderr)\n"
        "    raise SystemExit(2)\n"
        f"payloads = {{'list': {list_result!r}, 'thread': {thread_result!r}, 'ab': {result!r}}}\n"
        "output.write_text(payloads[kind], encoding='utf-8')\n",
        encoding="utf-8",
    )
    fake_bin.chmod(0o755)
    monkeypatch.setenv("CODEX_BIN", str(fake_bin))
    return fake_bin, log_path


def test_ab_test_screen_renders_and_requires_thread_selection(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AB_RESULTS_ROOT", str(tmp_path))
    monkeypatch.setenv("AB_RESULTS_WORKBOOK", str(tmp_path / "archive_ab_results.xlsx"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()

    assert app.radio[0].value == "Live Gmail"
    assert _button(app, "Gmail 새로고침")
    assert any(b.label == "Run A/B Test" for b in app.button)
    assert _button(app, "Run A/B Test").disabled is True
    assert any("A/B Skill Test" in element.value for element in app.title)


def test_ab_test_screen_shows_result_cards_for_selected_fixture(tmp_path: Path, monkeypatch) -> None:
    _write_fake_codex_binary(tmp_path, monkeypatch)

    app, _ = _app(tmp_path, monkeypatch)

    assert len(app.expander) == 1
    assert app.expander[0].label == "메일 본문 보기"
    assert any("From:" in item.value for item in app.markdown)
    assert any("To:" in item.value for item in app.markdown)
    assert any("CC:" in item.value for item in app.markdown)
    assert any("Date:" in item.value for item in app.markdown)
    assert any("Subject:" in item.value for item in app.markdown)
    assert not any("button_disabled_condition" in item.value for item in app.markdown)

    app = _button(app, "Run A/B Test").click().run()
    assert not app.exception
    assert _button(app, "Run A/B Test")
    assert len(app.dataframe) == 2
    for dataframe in app.dataframe:
        assert list(dataframe.value["항목"]) == list(RESULT_FIELDS)
        assert list(dataframe.value["값"]) == ["ok"] * len(RESULT_FIELDS)
    assert not any("Evaluation" in item.value for item in app.markdown)
    assert not any("Accuracy" in item.value for item in app.markdown)
    assert _button(app, "Export A to Excel")
    assert _button(app, "Export B to Excel")
    assert _button(app, "Export Both to Excel")

    app = _button(app, "Export A to Excel").click().run()
    assert any("WITH_SKILL result exported" in item.value for item in app.success)
    workbook = tmp_path / "archive_ab_results.xlsx"
    book = load_workbook(workbook, data_only=True)
    try:
        assert book["WITH_SKILL"].max_row == 2
        assert book["WITHOUT_SKILL"].max_row == 1
    finally:
        book.close()


def test_live_gmail_thread_is_fetched_once_and_reused_for_ab(tmp_path: Path, monkeypatch) -> None:
    _fake_bin, log_path = _write_counting_codex_binary(tmp_path, monkeypatch)
    monkeypatch.setenv("AB_RESULTS_ROOT", str(tmp_path))
    monkeypatch.setenv("AB_RESULTS_WORKBOOK", str(tmp_path / "archive_ab_results.xlsx"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()

    app = _button(app, "Gmail 새로고침").click().run()
    assert log_path.read_text(encoding="utf-8").splitlines() == ["list"]
    assert app.selectbox[0].value is None

    app = app.selectbox[0].set_value("thread-1").run()
    assert log_path.read_text(encoding="utf-8").splitlines() == ["list", "thread"]
    assert _button(app, "Run A/B Test").disabled is False
    assert len(app.expander) == 1
    assert app.expander[0].label == "메일 본문 보기"

    app = app.run()
    assert log_path.read_text(encoding="utf-8").splitlines() == ["list", "thread"]

    app = _button(app, "Run A/B Test").click().run()
    assert log_path.read_text(encoding="utf-8").splitlines() == ["list", "thread", "ab", "ab"]
    assert not app.exception


def test_cached_live_thread_fetches_only_on_cache_miss() -> None:
    calls = []
    cached_thread = EmailThread(
        thread_id="thread-1",
        messages=[
            EmailMessage(
                message_id="msg-1",
                thread_id="thread-1",
                sender="sender@example.com",
                recipients=["owner@example.com"],
                subject="견적 검토",
                sent_at="2026-08-08T09:00:00+09:00",
                body_text="본문",
            )
        ],
    )
    cache = {}

    def fetcher(thread_id: str):
        calls.append(thread_id)
        return cached_thread

    first = streamlit_app.cached_live_thread(" thread-1 ", cache, fetcher)
    second = streamlit_app.cached_live_thread("thread-1", cache, fetcher)

    assert first is cached_thread
    assert second is cached_thread
    assert calls == ["thread-1"]
    assert list(cache) == ["thread-1"]


def test_live_gmail_fetch_failure_is_visible_and_button_stays_disabled(tmp_path: Path, monkeypatch) -> None:
    _fake_bin, log_path = _write_counting_codex_binary(
        tmp_path,
        monkeypatch,
        fail_thread=True,
    )
    monkeypatch.setenv("AB_RESULTS_ROOT", str(tmp_path))
    monkeypatch.setenv("AB_RESULTS_WORKBOOK", str(tmp_path / "archive_ab_results.xlsx"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()

    app = _button(app, "Gmail 새로고침").click().run()
    app = app.selectbox[0].set_value("thread-1").run()

    assert log_path.read_text(encoding="utf-8").splitlines() == ["list", "thread"]
    assert _button(app, "Run A/B Test").disabled is True
    assert any("Gmail Thread 조회 실패" in item.value for item in app.error)


def test_refresh_invalidates_only_thread_with_new_message() -> None:
    cache = {
        "thread-1": EmailThread(
            thread_id="thread-1",
            messages=[
                EmailMessage(
                    message_id="msg-1",
                    thread_id="thread-1",
                    sender="sender@example.com",
                    recipients=["owner@example.com"],
                    subject="견적 검토",
                    sent_at="2026-08-08T09:00:00+09:00",
                    body_text="기존 메시지",
                )
            ],
        ),
        "thread-2": EmailThread(
            thread_id="thread-2",
            messages=[
                EmailMessage(
                    message_id="msg-2",
                    thread_id="thread-2",
                    sender="sender@example.com",
                    recipients=["owner@example.com"],
                    subject="변경 없음",
                    sent_at="2026-08-08T09:00:00+09:00",
                    body_text="기존 메시지",
                )
            ],
        ),
    }

    streamlit_app.invalidate_changed_thread_cache(
        [
            {"thread_id": "thread-1", "message_id": "msg-new"},
            {"thread_id": "thread-2", "message_id": "msg-2"},
        ],
        cache,
    )

    assert "thread-1" not in cache
    assert "thread-2" in cache
