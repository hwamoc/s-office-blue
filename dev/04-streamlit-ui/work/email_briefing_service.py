from __future__ import annotations

import json
from typing import Any

from main_service.codex_runner import CodexResult, CodexRunError, run_codex
from main_service.skill_registry import PROJECT_ROOT, SKILLS


DEV_CLASSIFIER_SKILL = "dev-email-classifier"
DEV_CLASSIFIER_DIR = (
    PROJECT_ROOT / "dev" / "01-email-classifier" / "work" / "email-classifier"
)
SKILLS[DEV_CLASSIFIER_SKILL] = DEV_CLASSIFIER_DIR


def _taxonomy() -> str:
    return (PROJECT_ROOT / "shared" / "taxonomy.md").read_text(encoding="utf-8")


def classify_emails(
    emails: list[dict[str, Any]], model: str | None = None
) -> dict[str, CodexResult]:
    """개발 중인 일괄 이메일 분류를 한 번의 Codex 실행으로 처리한다."""
    if not emails:
        return {}

    normalized_emails: list[dict[str, Any]] = []
    requested_keys: list[str] = []
    for index, email in enumerate(emails, start=1):
        normalized = dict(email)
        key = str(
            normalized.get("message_id")
            or normalized.get("case_id")
            or f"mail-{index}"
        )
        normalized["case_id"] = key
        normalized_emails.append(normalized)
        requested_keys.append(key)

    batch_result = run_codex(
        prompt=(
            ".agents/skills/dev-email-classifier/SKILL.md를 먼저 읽고 그 절차를 따르세요. "
            "input.json의 emails 배열에 있는 모든 이메일을 제공된 국문 taxonomy로 "
            "각각 분류하세요. 입력 순서와 case_id를 유지하고, 각 항목에 분류 근거와 "
            "다음 단계를 포함한 JSON 배열만 반환하세요."
        ),
        payload={"emails": normalized_emails, "taxonomy": _taxonomy()},
        skill=DEV_CLASSIFIER_SKILL,
        model=model,
        reasoning_effort="low",
    )
    parsed = batch_result.parsed
    if isinstance(parsed, dict):
        parsed = parsed.get("results")
    if not isinstance(parsed, list):
        raise CodexRunError("일괄 분류 결과가 JSON 배열 형식이 아닙니다.")

    results: dict[str, CodexResult] = {}
    for index, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        fallback_key = requested_keys[index] if index < len(requested_keys) else None
        key_value = item.get("case_id") or fallback_key
        if key_value is None:
            continue
        key = str(key_value)
        results[key] = CodexResult(
            text=json.dumps(item, ensure_ascii=False),
            parsed=item,
        )
    return results
