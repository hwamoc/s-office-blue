from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable

import streamlit as st


PROJECT_ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.ablation.skill_ab_test.excel_export import (
    ABResultExcelRepository,
    WITHOUT_SKILL,
    WITH_SKILL,
)
from experiments.ablation.skill_ab_test.gmail_adapter import CodexGmailGateway, GmailAdapter
from experiments.ablation.skill_ab_test.gmail_bridge import fetch_gmail_snapshot
from experiments.ablation.skill_ab_test.models import EmailThread
from experiments.ablation.skill_ab_test.runner import (
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    RESULT_FIELDS,
    run_ab_test,
)
from experiments.ablation.skill_ab_test.synthetic_fixtures import (
    SyntheticScenario,
    load_synthetic_scenarios,
)


def live_thread(thread_id: str) -> EmailThread:
    return GmailAdapter(CodexGmailGateway()).fetch_normalized_thread(thread_id)


def cached_live_thread(
    thread_id: str,
    cache: dict[str, EmailThread],
    fetcher: Callable[[str], EmailThread] | None = None,
) -> EmailThread:
    """Return a verified Gmail thread and cache it under its normalized provider ID."""
    cache_key = thread_id.strip()
    if not cache_key:
        raise ValueError("Gmail thread ID is empty.")
    if cache_key in cache:
        print(f"[Gmail Thread] selected_thread_id={cache_key} cache=hit")
        return cache[cache_key]

    print(f"[Gmail Thread] selected_thread_id={cache_key} cache=miss")
    fetched_thread = (fetcher or live_thread)(cache_key)
    if not isinstance(fetched_thread, EmailThread):
        raise RuntimeError("Gmail thread fetch did not return a valid EmailThread.")
    if fetched_thread.thread_id.strip() != cache_key:
        raise ValueError(
            f"Fetched Gmail thread ID '{fetched_thread.thread_id}' does not match "
            f"selected thread ID '{cache_key}'."
        )
    cache[cache_key] = fetched_thread
    return fetched_thread


def invalidate_changed_thread_cache(
    snapshot_messages: list[dict[str, Any]],
    cache: dict[str, EmailThread],
) -> None:
    """Invalidate only a cached thread for which the list exposes a new message ID."""
    for message in snapshot_messages:
        thread_id = str(message.get("thread_id") or "").strip()
        message_id = str(message.get("message_id") or "").strip()
        cached_thread = cache.get(thread_id)
        if not cached_thread or not message_id:
            continue
        if message_id not in {item.message_id for item in cached_thread.messages}:
            cache.pop(thread_id, None)


def clear_result() -> None:
    for key in (
        "skill_ab_result",
        "skill_ab_thread_id",
        "skill_ab_source",
        "skill_ab_input_key",
    ):
        st.session_state.pop(key, None)


def ab_export_repository() -> ABResultExcelRepository:
    repository_root = Path(
        os.environ.get("AB_RESULTS_ROOT", str(PROJECT_ROOT))
    ).resolve()
    configured = os.environ.get("AB_RESULTS_WORKBOOK", "artifacts/archive_ab_results.xlsx")
    workbook = Path(configured)
    if not workbook.is_absolute():
        workbook = repository_root / workbook
    return ABResultExcelRepository(workbook, repository_root)


def _gmail_label(message: dict[str, Any]) -> str:
    subject = message.get("subject") or "(제목 없음)"
    sender = message.get("sender") or "unknown sender"
    received_at = message.get("received_at") or "unknown date"
    return f"{subject} · {sender} · {received_at}"


def render_thread_messages(thread: EmailThread) -> None:
    with st.expander("메일 본문 보기", expanded=False):
        for index, message in enumerate(thread.messages, start=1):
            st.markdown(f"#### 메일 {index}")
            st.write(f"From: {message.sender}")
            st.write(f"To: {', '.join(message.recipients) or '없음'}")
            st.write(f"CC: {', '.join(message.cc) or '없음'}")
            st.write(f"Date: {message.sent_at.isoformat()}")
            st.write(f"Subject: {message.subject}")
            st.text(message.body_text)
            if index < len(thread.messages):
                st.divider()


def _export(
    sheet_name: str,
    source: str,
    thread_id: str,
    result: dict[str, Any],
    result_key: str,
) -> None:
    ab_export_repository().append_result(
        sheet_name,
        source,
        thread_id,
        result["model"],
        result["reasoning_effort"],
        result[result_key],
    )


def main() -> None:
    st.set_page_config(page_title="A/B Skill Test", page_icon="🧪", layout="wide")
    st.title("A/B Skill Test")
    st.caption(
        f"Same Gmail thread · Same {DEFAULT_MODEL} / {DEFAULT_REASONING_EFFORT} · "
        "Dev Skill vs No Skill"
    )

    source = st.radio(
        "Input source",
        ["Live Gmail", "Development fixtures"],
        horizontal=True,
        key="input_source",
    )
    if st.session_state.get("active_source") != source:
        clear_result()
        st.session_state.active_source = source

    fixture_selection: str | None = None
    selected_scenario: SyntheticScenario | None = None
    selected_thread_id: str | None = None
    if source == "Live Gmail":
        gmail_query = st.text_input(
            "Gmail 검색어",
            value="in:inbox newer_than:7d",
            key="archive_gmail_query",
        )
        if st.button("Gmail 새로고침", key="refresh_gmail"):
            with st.spinner("Gmail MCP에서 받은편지함을 읽고 있습니다..."):
                try:
                    messages = fetch_gmail_snapshot(gmail_query)
                    st.session_state.archive_gmail_messages = messages
                    thread_cache = st.session_state.setdefault(
                        "archive_gmail_thread_cache", {}
                    )
                    invalidate_changed_thread_cache(messages, thread_cache)
                    st.session_state.pop("gmail_thread_selection", None)
                    clear_result()
                except (ValueError, RuntimeError) as error:
                    st.error(f"Gmail MCP 조회 실패: {error}")
                else:
                    st.success(f"{len(messages)}개 메시지를 불러왔습니다.")

        gmail_messages: list[dict[str, Any]] = (
            st.session_state.get("archive_gmail_messages") or []
        )
        if gmail_messages:
            messages_by_thread_id: dict[str, dict[str, Any]] = {}
            for message in gmail_messages:
                thread_id = str(message.get("thread_id") or "").strip()
                if thread_id and thread_id not in messages_by_thread_id:
                    messages_by_thread_id[thread_id] = message
            thread_ids = list(messages_by_thread_id)
            if thread_ids:
                selected_thread_id = st.selectbox(
                    "Gmail Thread",
                    thread_ids,
                    index=None,
                    placeholder="분석할 Gmail Thread를 선택하세요.",
                    format_func=lambda value: _gmail_label(messages_by_thread_id[value]),
                    key="gmail_thread_selection",
                )
            else:
                st.error("Gmail 조회 결과에 유효한 thread_id가 없습니다.")
        else:
            st.info("Gmail 새로고침 후 테스트할 Thread를 선택하세요.")
    else:
        scenarios = load_synthetic_scenarios()
        scenarios_by_label = {scenario.label: scenario for scenario in scenarios}
        fixture_selection = st.selectbox(
            "Gmail Thread",
            list(scenarios_by_label),
            key="fixture_selection",
        )
        if fixture_selection is not None:
            selected_scenario = scenarios_by_label[fixture_selection]

    thread_for_ab: EmailThread | None = None
    if source == "Live Gmail" and selected_thread_id:
        thread_cache = st.session_state.setdefault("archive_gmail_thread_cache", {})
        try:
            thread_for_ab = cached_live_thread(selected_thread_id, thread_cache)
        except Exception as error:
            print(
                f"[Gmail Thread] selected_thread_id={selected_thread_id} "
                f"thread_for_ab=None error={error}"
            )
            st.error(f"Gmail Thread 조회 실패: {error}")
    elif source == "Development fixtures" and selected_scenario is not None:
        thread_for_ab = selected_scenario.thread

    input_key = f"{source}:{thread_for_ab.thread_id if thread_for_ab else ''}"
    previous_key = st.session_state.get("skill_ab_input_key")
    if previous_key and previous_key != input_key:
        clear_result()

    if thread_for_ab is not None:
        render_thread_messages(thread_for_ab)

    run_clicked = st.button(
        "Run A/B Test",
        key="run_skill_ab_test",
        disabled=thread_for_ab is None,
        type="primary",
    )
    if run_clicked and thread_for_ab is not None:
        try:
            with st.spinner("A/B 테스트를 실행하고 있습니다..."):
                st.session_state.skill_ab_result = run_ab_test(
                    thread_for_ab.model_dump(mode="json")
                )
                st.session_state.skill_ab_thread_id = thread_for_ab.thread_id
                st.session_state.skill_ab_source = source
                st.session_state.skill_ab_input_key = input_key
        except Exception as error:
            st.error(f"A/B 테스트 실패: {error}")

    ab_result = st.session_state.get("skill_ab_result")
    if not ab_result:
        st.info("Thread를 선택하고 Run A/B Test를 실행하세요.")
        return

    export_source = st.session_state.skill_ab_source
    export_thread_id = st.session_state.skill_ab_thread_id
    st.markdown("### Results")
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("A — WITH SKILL")
        st.dataframe(
            [{"항목": field, "값": ab_result["with_skill"][field]} for field in RESULT_FIELDS],
            hide_index=True,
            width="stretch",
        )
        if st.button("Export A to Excel", key="export_ab_with_skill"):
            try:
                _export(
                    WITH_SKILL,
                    export_source,
                    export_thread_id,
                    ab_result,
                    "with_skill",
                )
            except (OSError, ValueError) as error:
                st.error(f"Excel export failed: {error}")
            else:
                st.success("WITH_SKILL result exported")

    with right:
        st.subheader("B — WITHOUT SKILL")
        st.dataframe(
            [{"항목": field, "값": ab_result["general"][field]} for field in RESULT_FIELDS],
            hide_index=True,
            width="stretch",
        )
        if st.button("Export B to Excel", key="export_ab_without_skill"):
            try:
                _export(
                    WITHOUT_SKILL,
                    export_source,
                    export_thread_id,
                    ab_result,
                    "general",
                )
            except (OSError, ValueError) as error:
                st.error(f"Excel export failed: {error}")
            else:
                st.success("WITHOUT_SKILL result exported")

    if st.button("Export Both to Excel", key="export_ab_both"):
        try:
            ab_export_repository().append_results(
                [
                    (
                        WITH_SKILL,
                        export_source,
                        export_thread_id,
                        ab_result["model"],
                        ab_result["reasoning_effort"],
                        ab_result["with_skill"],
                    ),
                    (
                        WITHOUT_SKILL,
                        export_source,
                        export_thread_id,
                        ab_result["model"],
                        ab_result["reasoning_effort"],
                        ab_result["general"],
                    ),
                ]
            )
        except (OSError, ValueError) as error:
            st.error(f"Excel export failed: {error}")
        else:
            st.success("WITH_SKILL result exported")
            st.success("WITHOUT_SKILL result exported")


if __name__ == "__main__":
    main()
