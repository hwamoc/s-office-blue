from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from office_blue.ariba_sample_adapter import is_ariba_sample_list, message_from_ariba_sample  # noqa: E402
from office_blue.codex_gmail_bridge import fetch_gmail_snapshot  # noqa: E402
from office_blue.gmail_adapter import message_from_gmail_mcp  # noqa: E402
from office_blue.llm_reviewer import review_email_with_skill, review_email_without_skill  # noqa: E402
from office_blue.models import EmailMessage, ReviewResult  # noqa: E402


DEFAULT_QUERY = "in:inbox is:unread newer_than:7d (Ariba OR 구매 OR 승인 OR purchase OR approval)"
REVIEWERS = {
    "A · Skill 적용": review_email_with_skill,
    "B · Skill 미적용": review_email_without_skill,
}


def sync_imported_message(imported: EmailMessage | None, source_token: str | None) -> None:
    if imported is None or source_token is None:
        return
    if st.session_state.get("ab_source_token") == source_token:
        return
    st.session_state.ab_source_token = source_token
    st.session_state.ab_sender = imported.sender
    st.session_state.ab_subject = imported.subject
    st.session_state.ab_message_id = imported.message_id
    st.session_state.ab_thread_id = imported.thread_id
    st.session_state.ab_body = imported.body
    st.session_state.pop("ab_results", None)
    st.session_state.pop("ab_errors", None)


def run_comparison(message: EmailMessage) -> tuple[dict[str, ReviewResult], dict[str, str]]:
    results: dict[str, ReviewResult] = {}
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {executor.submit(reviewer, message): label for label, reviewer in REVIEWERS.items()}
        for future in as_completed(futures):
            label = futures[future]
            try:
                results[label] = future.result()
            except (ValueError, RuntimeError) as exc:
                errors[label] = str(exc)
    return results, errors


def missing_fields_text(result: ReviewResult) -> str:
    if not result.missing_fields:
        return "없음"
    return "\n\n".join(
        f"- {item.field}\n  - 사유: {item.reason}\n  - 질문: {item.question}"
        for item in result.missing_fields
    )


def draft_text(result: ReviewResult) -> str:
    if result.reply_draft is None:
        return "초안 없음"
    return (
        f"받는 사람: {result.reply_draft.to}\n"
        f"제목: {result.reply_draft.subject}\n\n"
        f"{result.reply_draft.body}"
    )


def render_variant_result(label: str, result: ReviewResult) -> None:
    description = (
        "purchase-email-agent Skill·참조 규칙·초안 템플릿 적용"
        if label.startswith("A")
        else "프로젝트와 격리된 환경에서 Skill 문서 없이 LLM 검토"
    )
    st.markdown(f"### {label}")
    st.caption(description)
    with st.container(border=True):
        st.markdown("#### 분류")
        st.write(result.classification)
        st.markdown("#### 검토 상태")
        st.write(result.status)
        st.markdown("#### 분류 근거")
        st.write(result.classification_reason)
        st.markdown("#### 미비 항목")
        st.markdown(missing_fields_text(result))
        st.markdown("#### 초안 생성 여부")
        st.write("생성됨" if result.reply_draft else "생성 안 됨")
        st.markdown("#### 초안 내용")
        st.text_area(
            f"{label} 초안",
            value=draft_text(result),
            height=320,
            disabled=True,
            label_visibility="collapsed",
            key=f"comparison_draft_{label}",
        )


st.set_page_config(page_title="Office Blue A/B Test", page_icon="✉️", layout="wide")
st.title("Ariba 이메일 보완 검토 A/B 테스트")
st.caption("동일한 이메일을 A와 B가 각각 검토한 결과를 한 화면에서 비교합니다.")
st.caption("실행 모델: GPT-5.4 · reasoning effort: low")
st.info("A는 전체 Skill 문서를 적용하고, B는 Skill 문서 없이 실행합니다. 두 결과는 외부 작업을 수행하지 않습니다.")

with st.expander("Gmail MCP 받은편지함", expanded=True):
    gmail_query = st.text_input("Gmail 검색어", value=DEFAULT_QUERY, key="ab_gmail_query")
    if st.button("Gmail 새로고침", key="ab_gmail_refresh"):
        with st.spinner("Gmail MCP에서 메일을 읽고 있습니다..."):
            try:
                st.session_state.ab_gmail_messages = fetch_gmail_snapshot(gmail_query)
            except (ValueError, RuntimeError) as exc:
                st.error(str(exc))
            else:
                st.success(f"{len(st.session_state.ab_gmail_messages)}개 메일을 불러왔습니다.")

imported: EmailMessage | None = None
source_token: str | None = None
gmail_messages = st.session_state.get("ab_gmail_messages", [])
if gmail_messages:
    selected_index = st.selectbox(
        "검토할 Gmail 메시지",
        range(len(gmail_messages)),
        format_func=lambda index: gmail_messages[index].get("subject") or "(제목 없음)",
        key="ab_gmail_selected",
    )
    try:
        imported = message_from_gmail_mcp(gmail_messages[selected_index])
        source_token = f"gmail:{imported.message_id}"
    except (ValueError, TypeError) as exc:
        st.error(f"Gmail MCP 메시지를 변환할 수 없습니다: {exc}")

uploaded = st.file_uploader("Gmail MCP 메시지 JSON 가져오기", type="json", key="ab_upload")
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
                key="ab_sample_selected",
            )
            imported = message_from_ariba_sample(uploaded_data[sample_index])
            source_token = f"sample:{uploaded.name}:{imported.message_id}"
            st.success(f"Ariba 샘플 {len(uploaded_data)}건을 불러왔습니다.")
        elif isinstance(uploaded_data, dict):
            imported = message_from_gmail_mcp(uploaded_data)
            source_token = f"upload:{uploaded.name}:{imported.message_id}"
            st.success("Gmail MCP 메시지를 불러왔습니다.")
        else:
            raise ValueError("지원하지 않는 JSON 구조입니다.")
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        st.error(f"JSON 메시지를 불러올 수 없습니다: {exc}")

sync_imported_message(imported, source_token)

with st.form("ab_email_review"):
    left, right = st.columns(2)
    with left:
        sender = st.text_input("발신자", key="ab_sender", placeholder="requester@example.com")
        subject = st.text_input("제목", key="ab_subject", placeholder="노트북 구매 요청")
    with right:
        message_id = st.text_input("Gmail 메시지 ID", key="ab_message_id")
        thread_id = st.text_input("Gmail 스레드 ID", key="ab_thread_id")
    body = st.text_area("이메일 본문", height=260, key="ab_body")
    submitted = st.form_submit_button("A/B 동시 검토", type="primary")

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
        with st.spinner("A와 B가 동일한 이메일을 각각 검토하고 있습니다..."):
            results, errors = run_comparison(message)
    except ValueError as exc:
        st.error(str(exc))
    else:
        st.session_state.ab_results = results
        st.session_state.ab_errors = errors

results = st.session_state.get("ab_results", {})
errors = st.session_state.get("ab_errors", {})
if results or errors:
    st.divider()
    st.header("A/B 비교 결과")
    for label, error in errors.items():
        st.error(f"{label} 실행 실패: {error}")
    columns = st.columns(2)
    for column, label in zip(columns, REVIEWERS, strict=True):
        with column:
            result = results.get(label)
            if result is None:
                st.warning(f"{label} 결과가 없습니다.")
            else:
                render_variant_result(label, result)
