from __future__ import annotations

import json
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape
from pathlib import Path
from typing import Any

import streamlit as st

from main_service.codex_runner import CodexResult
from main_service.service import (
    review_discussion_email,
    review_purchase_email,
)
from main_service.skill_registry import PROJECT_ROOT

from email_briefing_service import (
    BriefingErrorCode,
    BriefingServiceError,
    brief_gmail,
    brief_gmail_message,
    classify_emails,
)


DATA_DIR = PROJECT_ROOT / "data" / "synthetic" / "emails"
GMAIL_PREFETCH_EXECUTOR = ThreadPoolExecutor(max_workers=1)
GMAIL_PREFETCHES: dict[
    tuple[str, int, str | None],
    Future[tuple[list[dict[str, Any]], dict[str, CodexResult], str]],
] = {}


@dataclass(frozen=True)
class MailItem:
    data: dict[str, Any]

    @property
    def key(self) -> str:
        return str(self.data.get("message_id") or self.data.get("case_id", "mail"))


def load_synthetic_mail() -> list[MailItem]:
    return [
        MailItem(
            data=json.loads(path.read_text(encoding="utf-8")),
        )
        for path in sorted(DATA_DIR.glob("*.json"))
    ]


def result_value(result: CodexResult | None) -> Any:
    if result is None:
        return None
    return result.parsed if result.parsed is not None else result.text


def classification_name(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("classification", "category", "type", "분류", "유형"):
            if value.get(key):
                nested = value[key]
                if isinstance(nested, dict):
                    nested = nested.get("label") or nested.get("name") or nested
                return str(nested)
    return "분류 결과 확인"


def category_group(label: str) -> str:
    normalized = label.lower()
    if any(token in normalized for token in ("구매", "승인", "계약", "ariba")):
        return "구매·승인·계약"
    if any(token in normalized for token in ("논의", "질의", "보완", "discussion")):
        return "논의·질의"
    if any(token in normalized for token in ("공지", "일반", "notice")):
        return "공지·일반"
    return "확인 필요"


def inject_style() -> None:
    st.markdown(
        """
        <style>
        :root { --ink: #171717; --muted: #8a8a8a; --line: #ececec; --accent: #625bf6; }
        .stApp { background: #ffffff; color: var(--ink); }
        header[data-testid="stHeader"], [data-testid="stToolbar"],
        [data-testid="stDecoration"], #MainMenu { display: none !important; }
        .block-container { max-width: 1500px; padding: .65rem 1.2rem 2rem; }
        .appbar { height: 48px; display: flex; align-items: center; border-bottom: 1px solid var(--line); }
        .brand { color: var(--ink); font-size: .98rem; font-weight: 800; letter-spacing: -.035em; }
        .brand-mark { display: inline-block; width: 9px; height: 9px; margin-right: 9px;
                      background: var(--accent); border-radius: 3px; transform: rotate(45deg); }
        .source-status { color: #777; font-size: .76rem; background: #f5f5f6;
                         border-radius: 999px; padding: .35rem .65rem; }
        .pane-label { color: #a0a0a0; font-size: .68rem; font-weight: 750;
                      letter-spacing: .1em; margin: 1rem 0 .7rem; text-transform: uppercase; }
        .nav-item { color: #555; font-size: .88rem; padding: .5rem .55rem; border-radius: 8px; }
        .nav-active { color: #171717; background: #f4f4f5; font-weight: 700; }
        .mail-list-title { color: var(--ink); font-size: 1.15rem; font-weight: 750;
                       letter-spacing: -.03em; padding: .75rem 0 .45rem; }
        .mail-meta { color: var(--muted); font-size: .76rem; white-space: nowrap;
                     overflow: hidden; text-overflow: ellipsis; }
        .mail-subject { color: #242424; font-size: .88rem; font-weight: 650;
                        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .mail-preview { color: #8a8a8a; font-size: .78rem; white-space: nowrap;
                        overflow: hidden; text-overflow: ellipsis; }
        .priority { color: var(--accent); font-size: .68rem; font-weight: 750; }
        .detail-sender { color: #555; font-size: .82rem; }
        .detail-subject { color: #171717; font-size: 1.45rem; font-weight: 720;
                          letter-spacing: -.04em; line-height: 1.3; margin: .65rem 0 1.5rem; }
        .detail-body { color: #3f3f3f; font-size: .94rem; line-height: 1.75; }
        div[data-testid="stVerticalBlockBorderWrapper"] { background: white;
            border-color: var(--line); border-radius: 10px; box-shadow: none; }
        .stButton > button { border-radius: 8px; font-size: .8rem; font-weight: 650; min-height: 34px; }
        .stButton > button[kind="primary"] { background: var(--ink); border-color: var(--ink); }
        .stButton > button[kind="secondary"] { border-color: #e7e7e7; color: #555; }
        [data-testid="stPopover"] > div > button,
        [data-testid="stPopover"] button[kind="secondary"] {
            background: #ffffff !important;
            border-color: #dedee3 !important;
            color: #303036 !important;
        }
        [data-testid="stPopover"] > div > button:hover,
        [data-testid="stPopover"] button[kind="secondary"]:hover {
            background: #f5f5f7 !important;
            border-color: #cfcfd6 !important;
            color: #171717 !important;
        }
        [data-testid="stPopover"] button *,
        [data-testid="stPopover"] button:hover * { color: inherit !important; }
        [data-testid="stStatusWidget"] {
            background: #f7f7f8 !important;
            border: 1px solid #e5e5e8 !important;
            color: #242424 !important;
        }
        [data-testid="stStatusWidget"] summary,
        [data-testid="stStatusWidget"] summary:hover,
        [data-testid="stStatusWidget"] summary *,
        [data-testid="stStatusWidget"] [data-testid="stMarkdownContainer"],
        [data-testid="stStatusWidget"] [data-testid="stMarkdownContainer"] * {
            color: #242424 !important;
        }
        .briefing-status { display: flex; align-items: center; gap: .7rem;
            padding: .9rem 1rem; border-radius: 12px; font-size: .86rem;
            font-weight: 700; line-height: 1.4; margin: .35rem 0 .8rem; }
        .briefing-status-loading { color: #1b64da; background: #f2f8ff;
            border: 1px solid #d6e9ff; }
        .briefing-status-complete { color: #087f5b; background: #edfff8;
            border: 1px solid #c8f5e4; }
        .briefing-status-error { color: #d33b45; background: #fff1f2;
            border: 1px solid #ffd5d8; }
        .briefing-pulse { width: 9px; height: 9px; flex: 0 0 9px;
            border-radius: 50%; background: currentColor;
            animation: briefing-pulse 1.25s ease-in-out infinite; }
        @keyframes briefing-pulse {
            0%, 100% { opacity: .3; transform: scale(.82); }
            50% { opacity: 1; transform: scale(1); }
        }
        [data-testid="stAlert"] { border-radius: 8px; font-size: .82rem; }
        hr { border-color: var(--line) !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_toolbar(
    synthetic_items: list[MailItem],
) -> tuple[list[MailItem], str | None, bool, str, str, int]:
    _, filter_column, action_column = st.columns(
        [7, 1.1, 1.4], vertical_alignment="center"
    )
    with filter_column.popover("조회 범위", use_container_width=True):
        source_label = st.radio("데이터", ["Gmail", "테스트 데이터"], horizontal=True)
        gmail_query = "in:inbox"
        if source_label == "Gmail":
            today = date.today()
            date_range = st.date_input(
                "조회 기간", value=(today - timedelta(days=7), today)
            )
            unread_only = st.toggle("읽지 않은 메일만", value=True)
            if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
                start, end = date_range
                gmail_query = (
                    f"in:inbox after:{start.strftime('%Y/%m/%d')} "
                    f"before:{(end + timedelta(days=1)).strftime('%Y/%m/%d')}"
                )
            if unread_only:
                gmail_query += " is:unread"
        limit = int(st.number_input("최대 건수", 1, 50, 10))
        model_text = st.text_input("Codex 모델", placeholder="로컬 기본 모델")
    source = "gmail" if source_label == "Gmail" else "synthetic"
    items = [] if source == "gmail" else synthetic_items
    submitted = action_column.button(
        "브리핑 생성", type="primary", use_container_width=True
    )
    return (
        items[:limit],
        model_text.strip() or None,
        submitted,
        source,
        gmail_query,
        limit,
    )


def run_briefing(items: list[MailItem], model: str | None) -> None:
    results: dict[str, CodexResult] = {}
    errors: dict[str, str] = {}
    with st.status(
        f"메일 {len(items)}개를 한 번에 분석하고 있습니다.", expanded=True
    ) as status:
        st.write("분석이 끝나면 메일별 브리핑 결과가 함께 표시됩니다.")
        try:
            results = classify_emails([item.data for item in items], model)
            for item in items:
                if item.key not in results:
                    errors[item.key] = "일괄 분석 결과에서 이 메일의 결과를 찾지 못했습니다."
            _ = status.update(
                label=f"메일 {len(results)}/{len(items)}개 분석 완료",
                state="complete",
                expanded=False,
            )
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            errors = {item.key: message for item in items}
            _ = status.update(label="메일 분석에 실패했습니다.", state="error")
    st.session_state.classifications = results
    st.session_state.classification_errors = errors
    st.session_state.selected_mail = items[0].key if items else None


def gmail_prefetch(
    query: str, limit: int, model: str | None
) -> Future[tuple[list[dict[str, Any]], dict[str, CodexResult], str]]:
    key = (query, limit, model)
    future = GMAIL_PREFETCHES.get(key)
    if future is None:
        future = GMAIL_PREFETCH_EXECUTOR.submit(
            brief_gmail, query, max_results=limit, model=model
        )
        GMAIL_PREFETCHES[key] = future
    return future


def run_gmail_briefing(query: str, limit: int, model: str | None) -> list[MailItem]:
    progress = st.empty()
    progress.markdown(
        '<div class="briefing-status briefing-status-loading">'
        '<span class="briefing-pulse"></span>'
        '<span>Gmail을 조회하고 브리핑하고 있습니다.</span></div>',
        unsafe_allow_html=True,
    )
    try:
        emails, results, account_name = gmail_prefetch(query, limit, model).result()
    except BriefingServiceError as exc:
        GMAIL_PREFETCHES.pop((query, limit, model), None)
        st.session_state.briefing_error = {
            "code": exc.code.value,
            "message": exc.user_message,
        }
        progress.markdown(
            '<div class="briefing-status briefing-status-error">'
            '<span>브리핑에 실패했습니다.</span></div>',
            unsafe_allow_html=True,
        )
        return []

    items = [MailItem(data=email) for email in emails]
    st.session_state.gmail_items = items
    st.session_state.gmail_account_name = account_name
    st.session_state.classifications = results
    st.session_state.classification_errors = {}
    st.session_state.briefing_error = None
    st.session_state.selected_mail = items[0].key if items else None
    progress.markdown(
        '<div class="briefing-status briefing-status-complete">'
        f'<span>메일 {len(items)}개 브리핑 완료</span></div>',
        unsafe_allow_html=True,
    )
    return items


def render_mail_list(
    items: list[MailItem],
    classifications: dict[str, CodexResult],
    model: str | None,
) -> None:
    st.markdown('<div class="mail-list-title">분석 대상 메일</div>', unsafe_allow_html=True)
    st.caption(f"현재 조회 범위 · {len(items)}건")
    for item in items:
        value = result_value(classifications.get(item.key))
        label = classification_name(value)
        group = category_group(label)
        with st.container(border=True):
            title, action = st.columns([5, 1.35], vertical_alignment="center")
            with title:
                if group == "구매·승인·계약":
                    st.markdown('<div class="priority">● 우선 확인</div>', unsafe_allow_html=True)
                st.markdown(
                    f'<div class="mail-meta">{escape(str(item.data.get("sender", "발신인 없음")))}</div>'
                    f'<div class="mail-subject">{escape(str(item.data.get("subject", "제목 없음")))}</div>'
                    f'<div class="mail-preview">{escape(str(item.data.get("body", "")))}</div>',
                    unsafe_allow_html=True,
                )
            if action.button("보기", key=f"open-{item.key}", use_container_width=True):
                if item.data.get("body_loaded") is False:
                    with st.spinner("선택한 메일 본문을 불러오고 있습니다."):
                        try:
                            email, briefing = brief_gmail_message(
                                item.key, model=model
                            )
                        except BriefingServiceError as exc:
                            st.error(exc.user_message)
                        else:
                            gmail_items = st.session_state.get("gmail_items", [])
                            st.session_state.gmail_items = [
                                MailItem(data=email)
                                if existing.key == item.key
                                else existing
                                for existing in gmail_items
                            ]
                            classifications[item.key] = briefing
                            st.session_state.classifications = classifications
                            st.session_state.selected_mail = item.key
                            st.session_state.detail_result = None
                            st.rerun()
                else:
                    st.session_state.selected_mail = item.key
                    st.session_state.detail_result = None


def render_detail(item: MailItem, classification: CodexResult | None, model: str | None) -> None:
    st.markdown('<div class="pane-label">검토 브리핑</div>', unsafe_allow_html=True)
    with st.container():
        st.caption("원문" if item.data.get("body_loaded", True) else "Gmail 검색 요약")
        st.markdown(
            f'<div class="detail-sender">{escape(str(item.data.get("sender", "발신인 없음")))}</div>'
            f'<div class="detail-subject">{escape(str(item.data.get("subject", "제목 없음")))}</div>'
            f'<div class="detail-body">{escape(str(item.data.get("body", "본문 없음")))}</div>',
            unsafe_allow_html=True,
        )
        st.divider()
        st.markdown("**분류 및 다음 행동**")
        value = result_value(classification)
        if value is None:
            st.caption("상단에서 브리핑을 생성하면 근거, 누락 정보와 다음 행동을 정리합니다.")
            return
        if isinstance(value, (dict, list)):
            st.json(value)
        else:
            st.write(value)

        group = category_group(classification_name(value))
        if group == "구매·승인·계약":
            if st.button("구매·계약 상세 검토", type="primary", use_container_width=True):
                with st.spinner("필수 정보와 기대효과를 검토하고 있습니다."):
                    st.session_state.detail_result = review_purchase_email(
                        item.data, value, model
                    )
        elif group == "논의·질의":
            if st.button("논의·질의 상세 검토", type="primary", use_container_width=True):
                with st.spinner("결정과 미결 사항을 정리하고 있습니다."):
                    st.session_state.detail_result = review_discussion_email(
                        item.data, value, model
                    )

        detail = st.session_state.get("detail_result")
        if detail is not None:
            st.divider()
            st.markdown("##### 검토 브리핑")
            detail_value = result_value(detail)
            if isinstance(detail_value, (dict, list)):
                st.json(detail_value)
            else:
                st.write(detail_value)


def main() -> None:
    st.set_page_config(page_title="Office Blue · 메일 브리핑", page_icon="✦", layout="wide")
    inject_style()
    synthetic_items = load_synthetic_mail()

    st.markdown(
        """
        <div class="appbar">
          <div class="brand"><span class="brand-mark"></span>Office Blue</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    selected, model, submitted, source, gmail_query, limit = render_toolbar(
        synthetic_items
    )
    if source == "gmail":
        selected = st.session_state.get("gmail_items", [])
    if submitted:
        if source == "gmail":
            selected = run_gmail_briefing(gmail_query, limit, model)
        elif selected:
            run_briefing(selected, model)
        else:
            st.warning("분석할 테스트 메일이 없습니다.")

    briefing_error = st.session_state.get("briefing_error")
    if source == "gmail" and briefing_error:
        if briefing_error["code"] == BriefingErrorCode.AUTH_REQUIRED.value:
            st.warning(briefing_error["message"])
        else:
            st.error(briefing_error["message"])
        if st.button("다시 시도", type="primary"):
            selected = run_gmail_briefing(gmail_query, limit, model)

    classifications = st.session_state.get("classifications", {})
    errors = st.session_state.get("classification_errors", {})
    if errors:
        with st.expander(f"분석하지 못한 메일 {len(errors)}건"):
            for key, message in errors.items():
                st.error(f"{key}: {message}")

    if st.session_state.get("selected_mail") is None and selected:
        st.session_state.selected_mail = selected[0].key

    nav_column, list_column, detail_column = st.columns([1.1, 2.7, 4.6], gap="medium")
    with nav_column:
        st.markdown('<div class="pane-label">브리핑 결과</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="nav-item nav-active">전체&nbsp;&nbsp; {len(selected)}</div>',
            unsafe_allow_html=True,
        )
        st.markdown('<div class="nav-item">구매·승인·계약</div>', unsafe_allow_html=True)
        st.markdown('<div class="nav-item">논의·질의</div>', unsafe_allow_html=True)
        st.markdown('<div class="nav-item">공지·일반</div>', unsafe_allow_html=True)
        st.markdown('<div class="nav-item">직접 확인 필요</div>', unsafe_allow_html=True)
        st.markdown('<div class="pane-label">계정</div>', unsafe_allow_html=True)
        source_status = (
            st.session_state.get("gmail_account_name", "연결 확인 전")
            if source == "gmail"
            else "테스트 모드"
        )
        st.markdown(
            f'<div class="source-status">{source_status}</div>',
            unsafe_allow_html=True,
        )
    with list_column:
        render_mail_list(selected, classifications, model)
    selected_key = st.session_state.get("selected_mail")
    selected_item = next((item for item in selected if item.key == selected_key), None)
    with detail_column:
        if selected_item is not None:
            render_detail(selected_item, classifications.get(selected_item.key), model)
        else:
            st.markdown('<div class="pane-label">검토 브리핑</div>', unsafe_allow_html=True)
            st.caption("메일을 선택하세요.")


if __name__ == "__main__":
    main()
