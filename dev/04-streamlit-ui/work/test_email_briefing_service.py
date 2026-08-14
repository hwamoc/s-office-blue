from unittest.mock import patch

import pytest

from email_briefing_service import (
    BriefingErrorCode,
    BriefingServiceError,
    brief_gmail,
    brief_gmail_message,
    classify_emails,
)
from main_service.codex_runner import CodexResult


def test_classify_emails_uses_one_codex_run_and_indexes_results() -> None:
    emails = [
        {"case_id": "mail-1", "subject": "첫 번째"},
        {"message_id": "mail-2", "subject": "두 번째"},
    ]
    response = [
        {"case_id": "mail-1", "label": "공지"},
        {"case_id": "mail-2", "label": "일반 업무 이메일"},
    ]

    with patch("email_briefing_service.run_codex") as run:
        run.return_value = CodexResult(text="unused", parsed=response)
        results = classify_emails(emails, model="test-model")

    run.assert_called_once()
    assert list(results) == ["mail-1", "mail-2"]
    assert results["mail-1"].parsed == response[0]
    assert results["mail-2"].parsed == response[1]
    assert run.call_args.kwargs["payload"]["emails"][1]["case_id"] == "mail-2"
    assert ".agents/skills/dev-email-classifier/SKILL.md" in run.call_args.kwargs["prompt"]
    assert run.call_args.kwargs["skill"] == "dev-email-classifier"
    assert run.call_args.kwargs["model"] == "test-model"
    assert run.call_args.kwargs["reasoning_effort"] == "low"


def test_classify_emails_accepts_wrapped_results() -> None:
    response = {"results": [{"case_id": "mail-1", "label": "공지"}]}

    with patch("email_briefing_service.run_codex") as run:
        run.return_value = CodexResult(text="unused", parsed=response)
        results = classify_emails([{"case_id": "mail-1"}])

    assert results["mail-1"].parsed == response["results"][0]


def test_brief_gmail_fetches_then_classifies() -> None:
    payload = {
        "account": {"name": "blue", "nickname": None},
        "results": [
            {
                "email": {"message_id": "mail-1", "subject": "테스트"},
                "briefing": {"label": "공지", "summary": "요약"},
            }
        ]
    }

    with patch(
        "email_briefing_service._run_gmail_briefing_codex", return_value=payload
    ) as run:
        emails, results, account_name = brief_gmail(
            "in:inbox is:unread", max_results=5, model="test-model"
        )

    run.assert_called_once_with(
        "in:inbox is:unread", max_results=5, model="test-model"
    )
    assert emails[0]["case_id"] == "mail-1"
    assert results["mail-1"].parsed["label"] == "공지"
    assert account_name == "blue"


def test_brief_gmail_maps_auth_required() -> None:
    with patch(
        "email_briefing_service._run_gmail_briefing_codex",
        side_effect=RuntimeError("Gmail 조회 실패: Auth required"),
    ):
        with pytest.raises(BriefingServiceError) as caught:
            brief_gmail("in:inbox", max_results=5)

    assert caught.value.code == BriefingErrorCode.AUTH_REQUIRED


def test_brief_gmail_maps_codex_unavailable() -> None:
    with patch(
        "email_briefing_service._run_gmail_briefing_codex",
        side_effect=RuntimeError("failed to initialize in-process app-server client"),
    ):
        with pytest.raises(BriefingServiceError) as caught:
            brief_gmail("in:inbox", max_results=5)

    assert caught.value.code == BriefingErrorCode.CODEX_UNAVAILABLE


def test_brief_gmail_message_returns_loaded_body() -> None:
    payload = {
        "email": {"message_id": "mail-1", "body": "본문"},
        "briefing": {"label": "구매 요청", "summary": "요약"},
    }
    with patch(
        "email_briefing_service._run_connected_gmail_skill", return_value=payload
    ):
        email, briefing = brief_gmail_message("mail-1")

    assert email["body_loaded"] is True
    assert briefing.parsed["label"] == "구매 요청"
