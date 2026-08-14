from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from experiments.ablation.skill_ab_test.runner import (
    RESULT_FIELDS,
    build_analysis_prompt,
    build_codex_exec_command,
    build_execution_plan,
    detect_skill_paths,
    normalize_result,
    resolve_codex_binary,
    run_ab_test,
)


def _write_skill(project_root: Path, name: str) -> Path:
    skill_path = project_root / "dev" / "05-ablation" / "work" / "skills" / name / "SKILL.md"
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(f"# {name}\n", encoding="utf-8")
    return skill_path.resolve()


def test_purchase_context_selects_purchase_skill() -> None:
    project_root = Path(__file__).resolve().parents[1]
    thread_payload = {
        "messages": [
            {
                "subject": "Purchase request for new vendor quote",
                "body": "Please review the vendor quote and budget approval request.",
            }
        ]
    }

    skills = detect_skill_paths(project_root, thread_payload)

    assert any("email-archive-agent" in str(path) for path in skills)
    assert any("purchase-email-agent" in str(path) for path in skills)


def test_detect_skill_paths_uses_supplied_project_root(tmp_path: Path) -> None:
    email_skill = _write_skill(tmp_path, "email-archive-agent")
    purchase_skill = _write_skill(tmp_path, "purchase-email-agent")

    skills = detect_skill_paths(tmp_path, {"subject": "Purchase budget review"})

    assert skills == [email_skill, purchase_skill]


@pytest.mark.parametrize("keyword", ["구매", "투자", "예산", "견적", "품의", "계약"])
def test_korean_purchase_context_selects_purchase_skill(tmp_path: Path, keyword: str) -> None:
    _write_skill(tmp_path, "email-archive-agent")
    purchase_skill = _write_skill(tmp_path, "purchase-email-agent")

    skills = detect_skill_paths(tmp_path, {"messages": [{"body": f"{keyword} 검토 요청"}]})

    assert purchase_skill in skills


def test_general_prompt_avoids_skill_context() -> None:
    project_root = Path(__file__).resolve().parents[1]
    thread_payload = {"messages": [{"subject": "Weekly update", "body": "Please summarize this thread."}]}

    prompt = build_analysis_prompt(project_root, thread_payload, mode="general", skill_paths=[])

    assert "SKILL.md" not in prompt
    assert "SKILL FILES TO READ" not in prompt
    assert "OUTPUT SCHEMA" in prompt
    assert all(field in prompt for field in RESULT_FIELDS)


def test_general_prompt_is_schema_only_without_business_judgment_rules() -> None:
    project_root = Path(__file__).resolve().parents[1]
    thread_payload = {"messages": [{"subject": "Neutral", "body": "Neutral body"}]}

    prompt = build_analysis_prompt(project_root, thread_payload, mode="general", skill_paths=[])
    instructions = prompt.split("EMAIL THREAD DATA:\n", 1)[0]

    forbidden_instructions = (
        "latest confirmed/current amount",
        "이전값 → 최신값",
        "final decision",
        "remain open",
        "superseded",
        "conditional approval",
        "조건부 승인",
        "completed open item",
        "확인된 사실",
        "추론",
    )
    assert all(text not in instructions for text in forbidden_instructions)
    assert "Summarize the supplied email thread" in instructions
    assert "OUTPUT SCHEMA" in instructions


def test_skill_prompt_retains_existing_business_judgment_rules() -> None:
    project_root = Path(__file__).resolve().parents[1]
    skill_path = project_root / "dev" / "05-ablation" / "work" / "skills" / "email-archive-agent" / "SKILL.md"

    prompt = build_analysis_prompt(
        project_root,
        {"messages": [{"subject": "Neutral", "body": "Neutral body"}]},
        mode="skill",
        skill_paths=[skill_path],
    )
    instructions = prompt.split("EMAIL THREAD DATA:\n", 1)[0]

    assert "latest confirmed/current amount" in instructions
    assert "이전값 → 최신값" in instructions
    assert "final decision" in instructions
    assert "remain open" in instructions


def test_normalize_result_enforces_exact_fields_and_defaults() -> None:
    response = json.dumps(
        {
            "발신자": "홍길동",
            "날짜": "2026-08-08",
            "Topic": "설비 구매",
            "금액": "",
            "Business Impact": "생산성 향상",
            "Thread 진행 중 변경된 내용": "1억 원 → 9천만 원",
            "결정된 내용": "구매 승인",
            "Open Item": None,
            "추가 설명": "결과에 포함되면 안 됨",
        },
        ensure_ascii=False,
    )

    result = normalize_result(f"```json\n{response}\n```")

    assert tuple(result) == RESULT_FIELDS
    assert result["금액"] == "확인되지 않음"
    assert result["Open Item"] == "확인되지 않음"
    assert "추가 설명" not in result


def test_normalize_result_rejects_non_json_response() -> None:
    with pytest.raises(RuntimeError, match="8개 필드 JSON"):
        normalize_result("장문 설명")


def test_execution_plan_isolates_general_run_from_repo_context() -> None:
    project_root = Path(__file__).resolve().parents[1]
    thread_payload = {"messages": [{"subject": "Weekly update", "body": "Please summarize this thread."}]}

    plan, isolated_cwd = build_execution_plan(project_root, thread_payload, model="gpt-5.4-mini", reasoning_effort="low")

    assert plan["with_skill"]["cwd"] == str(project_root.resolve())
    assert plan["general"]["cwd"] != str(project_root.resolve())
    assert plan["general"]["cwd"] == str(isolated_cwd)
    assert isolated_cwd != project_root.resolve()
    assert not (isolated_cwd / "AGENTS.md").exists()
    assert not (isolated_cwd / ".agents").exists()
    assert not (isolated_cwd / "SKILL.md").exists()

    assert plan["with_skill"]["model"] == "gpt-5.4-mini"
    assert plan["general"]["model"] == "gpt-5.4-mini"
    assert plan["with_skill"]["reasoning_effort"] == "low"
    assert plan["general"]["reasoning_effort"] == "low"

    assert json.dumps(thread_payload, ensure_ascii=False, sort_keys=True) == json.dumps(
        json.loads(plan["with_skill"]["prompt"].split("EMAIL THREAD DATA:\n", 1)[1]),
        ensure_ascii=False,
        sort_keys=True,
    )
    assert json.dumps(thread_payload, ensure_ascii=False, sort_keys=True) == json.dumps(
        json.loads(plan["general"]["prompt"].split("EMAIL THREAD DATA:\n", 1)[1]),
        ensure_ascii=False,
        sort_keys=True,
    )

    assert "SKILL FILES TO READ" in plan["with_skill"]["prompt"]
    assert "dev/05-ablation/work/skills" in plan["with_skill"]["prompt"]
    assert "SKILL FILES TO READ" not in plan["general"]["prompt"]
    assert "SKILL.md" not in plan["general"]["prompt"]
    assert "dev/05-ablation/work/skills" not in plan["general"]["prompt"]
    assert not (isolated_cwd / "dev").exists()


def test_build_codex_exec_command_uses_config_style_override_by_default() -> None:
    command = build_codex_exec_command(
        prompt="hello",
        model="gpt-5.4-mini",
        reasoning_effort="low",
        output_path=Path("/tmp/out.txt"),
    )

    assert command[0:3] == ["codex", "exec", "--ephemeral"]
    assert any(arg == "--config" for arg in command)
    assert any("model_reasoning_effort=low" in arg for arg in command)


def test_build_codex_exec_command_can_use_legacy_reasoning_flag() -> None:
    command = build_codex_exec_command(
        prompt="hello",
        model="gpt-5.4-mini",
        reasoning_effort="low",
        output_path=Path("/tmp/out.txt"),
        use_config_override=False,
    )

    assert command[0:3] == ["codex", "exec", "--ephemeral"]
    assert any(arg == "--reasoning-effort" for arg in command)
    assert any(arg == "low" for arg in command)


def test_build_codex_exec_command_adds_skip_git_repo_check_only_for_general_run() -> None:
    general_command = build_codex_exec_command(
        prompt="hello",
        model="gpt-5.4-mini",
        reasoning_effort="low",
        output_path=Path("/tmp/out.txt"),
        skip_git_repo_check=True,
    )
    skill_command = build_codex_exec_command(
        prompt="hello",
        model="gpt-5.4-mini",
        reasoning_effort="low",
        output_path=Path("/tmp/out.txt"),
        skip_git_repo_check=False,
    )

    assert any(arg == "--skip-git-repo-check" for arg in general_command)
    assert not any(arg == "--skip-git-repo-check" for arg in skill_command)


def test_run_ab_test_fallback_preserves_binary_and_execution_options(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[tuple[list[str], Path]] = []
    attempts: dict[Path, int] = {}

    def fake_run(command: list[str], **kwargs):
        cwd = Path(kwargs["cwd"])
        commands.append((command, cwd))
        attempts[cwd] = attempts.get(cwd, 0) + 1
        if attempts[cwd] == 1:
            return subprocess.CompletedProcess(command, 2, stdout="", stderr="unknown flag --config")
        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.write_text(
            json.dumps({field: "ok" for field in RESULT_FIELDS}, ensure_ascii=False),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(
        "experiments.ablation.skill_ab_test.runner.resolve_codex_binary",
        lambda: "/custom/codex",
    )
    monkeypatch.setattr("experiments.ablation.skill_ab_test.runner.subprocess.run", fake_run)

    result = run_ab_test({"messages": [{"body": "Weekly update"}]})

    assert tuple(result["with_skill"]) == RESULT_FIELDS
    assert tuple(result["general"]) == RESULT_FIELDS
    assert set(result["with_skill"].values()) == {"ok"}
    assert set(result["general"].values()) == {"ok"}
    assert len(commands) == 4
    for command, _cwd in commands:
        assert command[0] == "/custom/codex"
        assert command[1:3] == ["exec", "--ephemeral"]
        assert command[command.index("--sandbox") + 1] == "read-only"
        assert "--output-last-message" in command

    skill_primary, skill_fallback, general_primary, general_fallback = [command for command, _cwd in commands]
    assert "--config" in skill_primary
    assert "--reasoning-effort" in skill_fallback
    assert "--skip-git-repo-check" not in skill_primary
    assert "--skip-git-repo-check" not in skill_fallback
    assert "--config" in general_primary
    assert "--reasoning-effort" in general_fallback
    assert "--skip-git-repo-check" in general_primary
    assert "--skip-git-repo-check" in general_fallback
    assert commands[0][1] == commands[1][1]
    assert commands[2][1] == commands[3][1]


def test_run_ab_test_logs_a_b_and_total_elapsed_time(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_run(command: list[str], **kwargs):
        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.write_text(
            json.dumps({field: "ok" for field in RESULT_FIELDS}, ensure_ascii=False),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    clock = iter([0.0, 1.0, 3.0, 4.0, 6.0, 8.0])
    monkeypatch.setattr(
        "experiments.ablation.skill_ab_test.runner.time.perf_counter",
        lambda: next(clock),
    )
    monkeypatch.setattr(
        "experiments.ablation.skill_ab_test.runner.resolve_codex_binary",
        lambda: "/custom/codex",
    )
    monkeypatch.setattr("experiments.ablation.skill_ab_test.runner.subprocess.run", fake_run)

    run_ab_test({"messages": [{"body": "Weekly update"}]})

    output = capsys.readouterr().out
    assert "[A/B Performance]" in output
    assert "A with skill: 2.0s" in output
    assert "B without skill: 2.0s" in output
    assert "total: 8.0s" in output


def test_resolve_codex_binary_prefers_codex_bin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_binary = Path("/tmp/fake-codex-bin")
    fake_binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    monkeypatch.setenv("CODEX_BIN", str(fake_binary))
    monkeypatch.setattr(
        "experiments.ablation.skill_ab_test.runner.shutil.which", lambda name: None
    )

    assert resolve_codex_binary() == str(fake_binary)
