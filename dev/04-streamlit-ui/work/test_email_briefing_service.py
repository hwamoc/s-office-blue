from unittest.mock import patch

from email_briefing_service import classify_emails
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
