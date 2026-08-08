from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from office_blue.ariba_sample_adapter import is_ariba_sample_list, message_from_ariba_sample  # noqa: E402
from office_blue.codex_gmail_bridge import fetch_gmail_snapshot  # noqa: E402
from office_blue.gmail_adapter import message_from_gmail_mcp  # noqa: E402
from office_blue.llm_reviewer import (  # noqa: E402
    review_email_with_skill,
    review_email_without_skill,
)
from office_blue.models import EmailMessage, ReviewResult  # noqa: E402


DEFAULT_QUERY = "in:inbox is:unread newer_than:7d (Ariba OR 구매 OR 승인 OR purchase OR approval)"


def render_result(result: ReviewResult, key_prefix: str) -> None:
    st.subheader("검토 결과")
    col1, col2, col3 = st.columns(3)
    col1.metric("분류", result.classification)
    col2.metric("검토 상태", result.status)
    col3.metric("업무 상태", result.workflow_state)

    st.markdown("#### 분류 근거")
    st.write(result.classification_reason)
    if result.conflicting_signals:
        st.markdown("#### 상충 또는 모호한 신호")
        for signal in result.conflicting_signals:
            st.write(f"- {signal}")

    if result.confirmed_facts:
        st.markdown("#### 확인된 정보")
        st.json(result.confirmed_facts)

    if result.missing_fields:
        st.markdown("#### 미비 항목")
        for item in result.missing_fields:
            with st.container(border=True):
                st.markdown(f"**{item.field}**")
                st.write(item.reason)
                st.caption(item.question)

    if result.reply_draft:
        st.markdown("#### 자동 답장 초안")
        st.info("초안만 생성되었습니다. 검토 및 명시적 승인 전에는 발송되지 않습니다.")
        st.text_input("받는 사람", value=result.reply_draft.to, disabled=True, key=f"{key_prefix}_draft_to")
        st.text_input("답장 제목", value=result.reply_draft.subject, disabled=True, key=f"{key_prefix}_draft_subject")
        st.text_area("답장 본문", value=result.reply_draft.body, height=280, key=f"{key_prefix}_draft_body")
        st.warning("현재 상태: WAITING_FOR_USER_APPROVAL")
    elif result.status in {"검토 가능", "승인 검토 가능"}:
        st.success("필수 정보가 확인되어 보완 요청 초안이 필요하지 않습니다.")


def render_variant(
    variant: str,
    description: str,
    reviewer: Callable[[EmailMessage], ReviewResult],
) -> None:
    prefix = variant.lower()
    st.markdown(f"### {variant} 버전")
    st.caption(description)

    with st.expander("Gmail MCP 받은편지함", expanded=True):
        gmail_query = st.text_input("Gmail 검색어", value=DEFAULT_QUERY, key=f"{prefix}_gmail_query")
        if st.button("Gmail 새로고침", key=f"{prefix}_gmail_refresh"):
            with st.spinner("Gmail MCP에서 메일을 읽고 있습니다..."):
                try:
                    st.session_state[f"{prefix}_gmail_messages"] = fetch_gmail_snapshot(gmail_query)
                except (ValueError, RuntimeError) as exc:
                    st.error(str(exc))
                else:
                    count = len(st.session_state[f"{prefix}_gmail_messages"])
                    st.success(f"{count}개 메일을 불러왔습니다.")

    gmail_messages = st.session_state.get(f"{prefix}_gmail_messages", [])
    imported = None
    if gmail_messages:
        selected_index = st.selectbox(
            "검토할 Gmail 메시지",
            range(len(gmail_messages)),
            format_func=lambda index: gmail_messages[index].get("subject") or "(제목 없음)",
            key=f"{prefix}_gmail_selected",
        )
        try:
            imported = message_from_gmail_mcp(gmail_messages[selected_index])
        except (ValueError, TypeError) as exc:
            st.error(f"Gmail MCP 메시지를 변환할 수 없습니다: {exc}")

    uploaded = st.file_uploader("Gmail MCP 메시지 JSON 가져오기", type="json", key=f"{prefix}_upload")
    if uploaded is not None:
        try:
            uploaded_data = json.load(uploaded)
            if is_ariba_sample_list(uploaded_data):
                sample_index = st.selectbox(
                    "검토할 Ariba 샘플",
                    range(len(uploaded_data)),
                    format_func=lambda index: (
                        f"{uploaded_data[index].get('pr_number')} · "
                        f"{uploaded_data[index].get('email_subject', '(제목 없음)')}"
                    ),
                    key=f"{prefix}_sample_selected",
                )
                imported = message_from_ariba_sample(uploaded_data[sample_index])
                st.success(f"Ariba 샘플 {len(uploaded_data)}건을 불러왔습니다.")
            elif isinstance(uploaded_data, dict):
                imported = message_from_gmail_mcp(uploaded_data)
                st.success("Gmail MCP 메시지를 불러왔습니다.")
            else:
                raise ValueError("지원하지 않는 JSON 구조입니다.")
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            st.error(f"JSON 메시지를 불러올 수 없습니다: {exc}")

    with st.form(f"{prefix}_email_review"):
        left, right = st.columns(2)
        with left:
            sender = st.text_input(
                "발신자",
                value=imported.sender if imported else "",
                placeholder="requester@example.com",
                key=f"{prefix}_sender",
            )
            subject = st.text_input(
                "제목",
                value=imported.subject if imported else "",
                placeholder="노트북 구매 요청",
                key=f"{prefix}_subject",
            )
        with right:
            message_id = st.text_input(
                "Gmail 메시지 ID",
                value=imported.message_id if imported else f"{prefix}-manual-input",
                key=f"{prefix}_message_id",
            )
            thread_id = st.text_input(
                "Gmail 스레드 ID",
                value=imported.thread_id if imported else f"{prefix}-manual-thread",
                key=f"{prefix}_thread_id",
            )
        body = st.text_area(
            "이메일 본문",
            value=imported.body if imported else "",
            height=260,
            placeholder="품목: 개발용 노트북\n목적: 신규 입사자 업무용\n수량: 3개",
            key=f"{prefix}_body",
        )
        submitted = st.form_submit_button("미비 항목 검토", type="primary", key=f"{prefix}_review_submit")

    if submitted:
        try:
            message = EmailMessage.from_dict(
                {
                    "message_id": message_id,
                    "thread_id": thread_id,
                    "sender": sender,
                    "subject": subject,
                    "body": body,
                }
            )
            with st.spinner(f"{variant} 버전으로 전체 문맥을 분석하고 있습니다..."):
                result = reviewer(message)
        except (ValueError, RuntimeError) as exc:
            st.error(str(exc))
        else:
            st.session_state[f"{prefix}_review_result"] = result

    result = st.session_state.get(f"{prefix}_review_result")
    if result is not None:
        render_result(result, prefix)


st.set_page_config(page_title="Office Blue A/B Test", page_icon="✉️", layout="wide")
st.title("Ariba 이메일 보완 검토 A/B 테스트")
st.caption("동일한 입력과 출력 형식에서 Skill 문서 제공 여부만 바꿔 전체 검토 결과를 비교합니다.")
st.caption("실행 모델: GPT-5.4 · reasoning effort: low")
st.info("A와 B는 서로 독립적으로 실행됩니다. 같은 이메일을 선택하면 분류 결과와 근거를 비교할 수 있습니다.")

tab_a, tab_b = st.tabs(["A · Skill 적용", "B · Skill 미적용"])
with tab_a:
    render_variant(
        "A",
        "purchase-email-agent의 전체 Skill·참조 규칙·초안 템플릿으로 모든 검토 단계를 수행합니다.",
        review_email_with_skill,
    )
with tab_b:
    render_variant(
        "B",
        "프로젝트와 격리된 위치에서 Skill 문서 없이 LLM이 전체 검토를 수행합니다.",
        review_email_without_skill,
    )
