import unittest
import json
from unittest.mock import patch

from office_blue.models import ClassificationDecision, EmailMessage
from office_blue.gmail_adapter import message_from_gmail_mcp
from office_blue.llm_reviewer import review_email_with_skill, review_email_without_skill
from office_blue.codex_gmail_bridge import fetch_gmail_snapshot
from office_blue.ariba_sample_adapter import is_ariba_sample_list, message_from_ariba_sample
from office_blue.reviewer import review_email
from office_blue.semantic_classifier import classify_email_without_skill


def email(subject: str, body: str) -> EmailMessage:
    return EmailMessage(
        message_id="msg-1",
        thread_id="thread-1",
        sender="requester@example.com",
        recipients=["buyer@example.com"],
        subject=subject,
        body=body,
    )


def classified_as(value: str):
    def classify(_: EmailMessage) -> ClassificationDecision:
        return ClassificationDecision(value, f"테스트에서 {value} 의도를 확인함", [])

    return classify


class ReviewEmailTests(unittest.TestCase):
    @staticmethod
    def _full_review_result() -> dict:
        return {
            "classification": "구매 요청",
            "status": "정보 보완 필요",
            "workflow_state": "WAITING_FOR_USER_APPROVAL",
            "classification_reason": "상품 구매가 주된 요청입니다.",
            "conflicting_signals": [],
            "confirmed_facts": [{"field": "item_or_service", "value": "노트북"}],
            "missing_fields": [
                {"field": "supplier", "reason": "공급사가 없습니다.", "question": "공급사는 어디인가요?"}
            ],
            "needs_user_confirmation": ["답장 초안을 검토해야 합니다."],
            "reply_draft": {
                "to": "requester@example.com",
                "subject": "Re: [보완 요청] 노트북 구매",
                "body": "안녕하세요.\n\n- supplier: 공급사는 어디인가요?\n\n감사합니다.",
            },
        }

    def test_a_variant_uses_skill_for_full_review(self) -> None:
        def completed(command, **_kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(self._full_review_result(), output, ensure_ascii=False)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.llm_reviewer.subprocess.run", side_effect=completed) as mocked:
            result = review_email_with_skill(email("노트북 구매", "품목: 노트북"), timeout=1)

        command = mocked.call_args.args[0]
        prompt = command[-1]
        self.assertIn("<skill_documents>", prompt)
        self.assertIn("field-checklist.md", prompt)
        self.assertIn("clarification-email.md", prompt)
        self.assertEqual(result.missing_fields[0].field, "supplier")
        self.assertIsNotNone(result.reply_draft)

    def test_a_variant_normalizes_ready_status_when_missing_fields_exist(self) -> None:
        llm_result = self._full_review_result()
        llm_result["classification"] = "구매 승인 요청"
        llm_result["status"] = "승인 검토 가능"
        llm_result["workflow_state"] = "REVIEW_BRIEF_READY"

        def completed(command, **_kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(llm_result, output, ensure_ascii=False)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.llm_reviewer.subprocess.run", side_effect=completed):
            result = review_email_with_skill(email("구매 승인 요청", "공급사 정보 없음"), timeout=1)

        self.assertEqual(result.status, "정보 보완 필요")
        self.assertEqual(result.workflow_state, "WAITING_FOR_USER_APPROVAL")
        self.assertIsNotNone(result.reply_draft)

    def test_a_variant_regenerates_missing_draft_from_clarification_template(self) -> None:
        full_result = self._full_review_result()
        full_result["reply_draft"] = None
        calls = 0

        def completed(command, **_kwargs):
            nonlocal calls
            calls += 1
            output_path = command[command.index("--output-last-message") + 1]
            payload = full_result if calls == 1 else {
                "to": "requester@example.com",
                "subject": "제목: [보완 요청] 노트북 구매",
                "body": "제목: [보완 요청] 노트북 구매\n> 발송하지 않음\n공급사는 어디인가요?\n{{보내는 사람}}",
            }
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(payload, output, ensure_ascii=False)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.llm_reviewer.subprocess.run", side_effect=completed) as mocked:
            result = review_email_with_skill(email("노트북 구매", "품목: 노트북"), timeout=1)

        draft_prompt = mocked.call_args_list[1].args[0][-1]
        self.assertIn("clarification-email.md", draft_prompt)
        self.assertIn("decision-rules.md", draft_prompt)
        self.assertIsNotNone(result.reply_draft)
        self.assertEqual(result.reply_draft.subject, "[보완 요청] 노트북 구매")
        self.assertIn("공급사는 어디인가요?", result.reply_draft.body)
        self.assertNotIn("{{보내는 사람}}", result.reply_draft.body)
        self.assertNotIn("발송하지 않음", result.reply_draft.body)
        self.assertNotIn("제목:", result.reply_draft.body)

    def test_a_variant_regenerates_draft_with_empty_recipient(self) -> None:
        full_result = self._full_review_result()
        full_result["reply_draft"]["to"] = ""
        calls = 0

        def completed(command, **_kwargs):
            nonlocal calls
            calls += 1
            output_path = command[command.index("--output-last-message") + 1]
            payload = full_result if calls == 1 else {
                "to": "requester@example.com",
                "subject": "[보완 요청] 노트북 구매",
                "body": "안녕하세요, requester@example.com님. 공급사는 어디인가요?",
            }
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(payload, output, ensure_ascii=False)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.llm_reviewer.subprocess.run", side_effect=completed):
            result = review_email_with_skill(email("노트북 구매", "품목: 노트북"), timeout=1)

        self.assertEqual(calls, 2)
        self.assertEqual(result.reply_draft.to, "requester@example.com")

    def test_a_variant_marks_clarification_draft_as_information_needed(self) -> None:
        full_result = self._full_review_result()
        full_result["status"] = "승인 검토 가능"
        full_result["workflow_state"] = "REVIEW_BRIEF_READY"
        full_result["missing_fields"] = []

        def completed(command, **_kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(full_result, output, ensure_ascii=False)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.llm_reviewer.subprocess.run", side_effect=completed):
            result = review_email_with_skill(email("구매 승인 요청", "검토 요청"), timeout=1)

        self.assertEqual(result.status, "정보 보완 필요")
        self.assertEqual(result.workflow_state, "WAITING_FOR_USER_APPROVAL")

    def test_b_variant_is_isolated_and_uses_no_skill_for_full_review(self) -> None:
        def completed(command, **_kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(self._full_review_result(), output, ensure_ascii=False)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.llm_reviewer.subprocess.run", side_effect=completed) as mocked:
            result = review_email_without_skill(email("노트북 구매", "품목: 노트북"), timeout=1)

        command = mocked.call_args.args[0]
        prompt = command[-1]
        self.assertIn("--skip-git-repo-check", command)
        self.assertNotIn("<skill_documents>", prompt)
        self.assertNotIn("field-checklist.md", prompt)
        self.assertEqual(result.source, "B(Skill 미적용)")

    def test_b_variant_prompt_does_not_include_skill_documents(self) -> None:
        def completed(command, **_kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump(
                    {
                        "classification": "공지",
                        "reason": "추가 작업 없는 안내",
                        "conflicting_signals": [],
                    },
                    output,
                    ensure_ascii=False,
                )
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.semantic_classifier.subprocess.run", side_effect=completed) as mocked:
            decision = classify_email_without_skill(
                email("처리 완료 안내", "추가 작업 없이 완료 사실을 안내합니다."), timeout=1
            )

        prompt = mocked.call_args.args[0][-1]
        command = mocked.call_args.args[0]
        self.assertEqual(command[command.index("--model") + 1], "gpt-5.4")
        self.assertIn('model_reasoning_effort="low"', command)
        self.assertNotIn("<skill_documents>", prompt)
        self.assertNotIn("decision-rules.md", prompt)
        self.assertEqual(decision.classification, "공지")

    def test_classification_decision_rejects_unknown_type(self) -> None:
        with self.assertRaises(ValueError):
            ClassificationDecision.from_dict(
                {"classification": "키워드 임의 분류", "reason": "테스트", "conflicting_signals": []}
            )

    def test_ariba_sample_is_normalized(self) -> None:
        sample = {
            "id": 21,
            "pr_number": "PR33011",
            "type": "Opex",
            "email_subject": "Action required: Approve PR33011",
            "requester": "홍길동",
            "vendor": "Blue Co",
            "total_amount": "10,000,000 KRW",
            "description": "업무용 소프트웨어 구매",
            "recent_comments": "검토 요청",
            "cost_breakdown": {"has_data": False, "details": ""},
            "expected_effects": {"has_data": True, "details": "업무시간 단축"},
        }
        self.assertTrue(is_ariba_sample_list([sample]))
        message = message_from_ariba_sample(sample)
        self.assertEqual(message.thread_id, "ariba-PR33011")
        self.assertIn("비용 산출 근거: unknown", message.body)
        result = review_email(message, classifier=classified_as("구매 승인 요청"))
        self.assertIn("cost_breakdown", {item.field for item in result.missing_fields})

    def test_gmail_bridge_rejects_empty_query(self) -> None:
        with self.assertRaises(ValueError):
            fetch_gmail_snapshot("  ")

    def test_gmail_bridge_uses_low_gpt_5_4(self) -> None:
        def completed(command, **_kwargs):
            output_path = command[command.index("--output-last-message") + 1]
            with open(output_path, "w", encoding="utf-8") as output:
                json.dump({"emails": []}, output)
            return type("Completed", (), {"returncode": 0, "stderr": ""})()

        with patch("office_blue.codex_gmail_bridge.subprocess.run", side_effect=completed) as mocked:
            self.assertEqual(fetch_gmail_snapshot("in:inbox", timeout=1), [])

        command = mocked.call_args.args[0]
        self.assertEqual(command[command.index("--model") + 1], "gpt-5.4")
        self.assertIn('model_reasoning_effort="low"', command)

    def test_gmail_mcp_message_is_normalized(self) -> None:
        message = message_from_gmail_mcp(
            {
                "id": "gmail-1",
                "threadId": "thread-1",
                "from": "requester@example.com",
                "to": "buyer@example.com",
                "subject": "구매 요청",
                "body_text": "품목: 노트북",
            }
        )
        self.assertEqual(message.message_id, "gmail-1")
        self.assertEqual(message.recipients, ["buyer@example.com"])

    def test_missing_supplier_and_amount_creates_draft(self) -> None:
        result = review_email(
            email(
                "노트북 구매 요청",
                "품목: 노트북\n목적: 신규 입사자 업무용\n수량: 3개\n납기: 8월 20일까지",
            ),
            classifier=classified_as("구매 요청"),
        )
        self.assertEqual(result.classification, "구매 요청")
        self.assertIn("구매 요청", result.classification_reason)
        self.assertEqual(result.status, "정보 보완 필요")
        self.assertEqual(result.workflow_state, "WAITING_FOR_USER_APPROVAL")
        self.assertEqual({item.field for item in result.missing_fields}, {"supplier", "amount"})
        self.assertIsNotNone(result.reply_draft)
        self.assertEqual(result.reply_draft.to, "requester@example.com")

    def test_complete_purchase_is_ready_without_draft(self) -> None:
        result = review_email(
            email(
                "소프트웨어 구매 요청",
                "품목: 분석 서비스\n목적: 업무 효율화를 위해 필요\n공급사: Blue Co\n"
                "금액: KRW 1,200,000\n수량: 10 licenses\n납기: 8월 20일까지",
            ),
            classifier=classified_as("구매 요청"),
        )
        self.assertEqual(result.status, "검토 가능")
        self.assertEqual(result.workflow_state, "REVIEW_BRIEF_READY")
        self.assertIsNone(result.reply_draft)

    def test_notice_does_not_generate_purchase_questions(self) -> None:
        result = review_email(
            email("시스템 점검 공지", "금요일 저녁에 시스템 점검을 안내드립니다."),
            classifier=classified_as("공지"),
        )
        self.assertEqual(result.classification, "공지")
        self.assertEqual(result.workflow_state, "BRIEFING_READY")
        self.assertEqual(result.missing_fields, [])

    def test_empty_required_input_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            EmailMessage.from_dict({"message_id": "1", "sender": "a@example.com", "subject": "", "body": "x"})


if __name__ == "__main__":
    unittest.main()
