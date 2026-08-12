from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


EMAIL_CLASSIFICATIONS = {
    "구매 요청",
    "구매 승인 요청",
    "계약 관련",
    "보완 요청 또는 질의",
    "공지",
    "일반 업무 이메일",
    "분류 불가",
}


@dataclass(frozen=True)
class EmailMessage:
    message_id: str
    thread_id: str
    sender: str
    recipients: list[str]
    subject: str
    body: str
    received_at: str = ""
    attachments: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EmailMessage":
        required = ("message_id", "sender", "subject", "body")
        missing = [key for key in required if not str(data.get(key, "")).strip()]
        if missing:
            raise ValueError(f"Required email fields are empty: {', '.join(missing)}")
        recipients = data.get("recipients", [])
        attachments = data.get("attachments", [])
        if isinstance(recipients, str):
            recipients = [recipients]
        if isinstance(attachments, str):
            attachments = [attachments]
        return cls(
            message_id=str(data["message_id"]),
            thread_id=str(data.get("thread_id") or data["message_id"]),
            sender=str(data["sender"]),
            recipients=[str(value) for value in recipients],
            subject=str(data["subject"]),
            body=str(data["body"]),
            received_at=str(data.get("received_at", "")),
            attachments=[str(value) for value in attachments],
        )


@dataclass(frozen=True)
class MissingField:
    field: str
    reason: str
    question: str


@dataclass(frozen=True)
class ReplyDraft:
    to: str
    subject: str
    body: str


@dataclass(frozen=True)
class ClassificationDecision:
    classification: str
    reason: str
    conflicting_signals: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ClassificationDecision":
        classification = str(data.get("classification", "")).strip()
        reason = str(data.get("reason", "")).strip()
        signals = data.get("conflicting_signals", [])
        if classification not in EMAIL_CLASSIFICATIONS:
            raise ValueError(f"지원하지 않는 이메일 분류입니다: {classification}")
        if not reason:
            raise ValueError("이메일 분류 근거가 비어 있습니다.")
        if not isinstance(signals, list):
            raise TypeError("상충 신호는 목록이어야 합니다.")
        return cls(classification, reason, [str(value) for value in signals])


@dataclass(frozen=True)
class ReviewResult:
    message_id: str
    thread_id: str
    classification: str
    status: str
    workflow_state: str
    confirmed_facts: dict[str, str]
    missing_fields: list[MissingField]
    needs_user_confirmation: list[str]
    reply_draft: ReplyDraft | None
    classification_reason: str = ""
    conflicting_signals: list[str] = field(default_factory=list)
    source: str = "normalized Gmail MCP result"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_llm_dict(
        cls,
        message: EmailMessage,
        data: dict[str, Any],
        source: str,
    ) -> "ReviewResult":
        decision = ClassificationDecision.from_dict(
            {
                "classification": data.get("classification"),
                "reason": data.get("classification_reason"),
                "conflicting_signals": data.get("conflicting_signals", []),
            }
        )
        missing_data = data.get("missing_fields", [])
        facts_data = data.get("confirmed_facts", [])
        confirmations = data.get("needs_user_confirmation", [])
        if not isinstance(missing_data, list) or not isinstance(facts_data, list):
            raise TypeError("검토 결과 목록 형식이 올바르지 않습니다.")
        if not isinstance(confirmations, list):
            raise TypeError("사용자 확인 목록 형식이 올바르지 않습니다.")
        missing = [
            MissingField(str(item["field"]), str(item["reason"]), str(item["question"]))
            for item in missing_data
        ]
        facts = {str(item["field"]): str(item["value"]) for item in facts_data}
        draft_data = data.get("reply_draft")
        draft = None
        if draft_data is not None:
            draft = ReplyDraft(str(draft_data["to"]), str(draft_data["subject"]), str(draft_data["body"]))
        return cls(
            message_id=message.message_id,
            thread_id=message.thread_id,
            classification=decision.classification,
            status=str(data["status"]),
            workflow_state=str(data["workflow_state"]),
            confirmed_facts=facts,
            missing_fields=missing,
            needs_user_confirmation=[str(value) for value in confirmations],
            reply_draft=draft,
            classification_reason=decision.reason,
            conflicting_signals=decision.conflicting_signals,
            source=source,
        )
