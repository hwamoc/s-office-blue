from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEV_SKILLS_ROOT = PROJECT_ROOT / "dev" / "05-ablation" / "work" / "skills"
DEFAULT_MODEL = "gpt-5.4-mini"
DEFAULT_REASONING_EFFORT = "low"
RESULT_FIELDS = (
    "발신자",
    "날짜",
    "Topic",
    "금액",
    "Business Impact",
    "Thread 진행 중 변경된 내용",
    "결정된 내용",
    "Open Item",
)


def resolve_codex_binary() -> str:
    """Resolve the Codex CLI path using CODEX_BIN first, then PATH."""
    explicit_path = os.environ.get("CODEX_BIN")
    if explicit_path:
        candidate = Path(explicit_path).expanduser()
        if candidate.exists():
            return str(candidate)
        resolved_from_path = shutil.which(explicit_path)
        if resolved_from_path:
            return resolved_from_path
        raise RuntimeError(
            f"CODEX_BIN points to a non-existent or unresolvable binary: {explicit_path}"
        )

    resolved = shutil.which("codex")
    if resolved:
        return resolved
    raise RuntimeError(
        "Codex CLI binary could not be resolved. Set CODEX_BIN to the full path to the `codex` executable or ensure `codex` is on PATH."
    )


def build_codex_exec_command(
    prompt: str,
    model: str | None,
    reasoning_effort: str | None,
    output_path: Path,
    use_config_override: bool = True,
    skip_git_repo_check: bool = False,
    codex_binary: str | None = None,
) -> list[str]:
    """Build a Codex exec command that works across CLI variants."""
    command = [
        codex_binary or "codex",
        "exec",
        "--ephemeral",
        "--sandbox",
        "read-only",
        "--output-last-message",
        str(output_path),
    ]
    if model:
        command.extend(["--model", model])

    if reasoning_effort:
        if use_config_override:
            command.extend(["--config", f"model_reasoning_effort={reasoning_effort}"])
        else:
            command.extend(["--reasoning-effort", reasoning_effort])

    if skip_git_repo_check:
        command.append("--skip-git-repo-check")

    command.append(prompt)
    return command


def _looks_like_unsupported_config_override(stderr: str, stdout: str) -> bool:
    combined = f"{stderr}\n{stdout}".lower()
    return any(token in combined for token in ["unknown flag", "unrecognized option", "unexpected argument", "did not recognize", "unknown argument"])
def detect_skill_paths(project_root: Path, thread_payload: dict[str, Any]) -> list[Path]:
    """Return the skill files that should be applied for a thread payload."""
    project_root = project_root.resolve()
    dev_skills_root = project_root / "dev" / "05-ablation" / "work" / "skills"
    email_skill = dev_skills_root / "email-archive-agent" / "SKILL.md"
    purchase_skill = dev_skills_root / "purchase-email-agent" / "SKILL.md"
    skills: list[Path] = []
    if email_skill.exists():
        skills.append(email_skill)

    text = json.dumps(thread_payload, ensure_ascii=False).lower()
    purchase_keywords = ("purchase", "investment", "budget", "구매", "투자", "예산", "견적", "품의", "계약")
    if any(keyword in text for keyword in purchase_keywords) and purchase_skill.exists():
        skills.append(purchase_skill)

    return [path.resolve() for path in skills]


def build_analysis_prompt(project_root: Path, thread_payload: dict[str, Any], mode: str, skill_paths: list[Path]) -> str:
    """Build a prompt that either reads the actual skill files or stays generic."""
    payload_json = json.dumps(thread_payload, ensure_ascii=False, indent=2)
    output_schema = json.dumps({field: "문자열" for field in RESULT_FIELDS}, ensure_ascii=False, indent=2)
    output_instructions = (
        "Return only one valid JSON object using exactly the following eight fields in this order. "
        "Do not add markdown, commentary, warnings, or any other fields. "
        "Use '없음' or '확인되지 않음' when a value is unavailable. "
        "For 금액, use the latest confirmed/current amount in the thread. "
        "Express changes as '이전값 → 최신값'. "
        "For 결정된 내용, use the thread's final decision. "
        "For Open Item, include only actions or pending items that remain open.\n\n"
        f"OUTPUT SCHEMA:\n{output_schema}\n\n"
    )
    if mode == "skill":
        skill_refs = "\n".join(
            f"- {path.relative_to(project_root).as_posix()}"
            for path in skill_paths
        )
        return (
            "Analyze the supplied Gmail thread with the same model and reasoning level as the general run. "
            "Before answering, read the project skill files at the repository paths listed below and apply their rules while reasoning. "
            "Do not quote or paste the skill contents into the answer. Use the skill files as instructions for the analysis.\n\n"
            f"SKILL FILES TO READ:\n{skill_refs or '- (none found)'}\n\n"
            f"{output_instructions}"
            f"EMAIL THREAD DATA:\n{payload_json}"
        )

    general_output_instructions = (
        "Summarize the supplied email thread as one valid JSON object using exactly "
        "the following eight fields in this order. Do not add markdown, commentary, "
        "warnings, or any other fields.\n\n"
        f"OUTPUT SCHEMA:\n{output_schema}\n\n"
    )
    return (
        f"{general_output_instructions}"
        f"EMAIL THREAD DATA:\n{payload_json}"
    )


def normalize_result(raw_response: str) -> dict[str, str]:
    """Parse a model response and enforce the exact A/B result schema."""
    text = raw_response.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError("Codex 응답이 요구된 8개 필드 JSON 형식이 아닙니다.") from error
    if not isinstance(payload, dict):
        raise RuntimeError("Codex 응답은 8개 필드를 가진 JSON object여야 합니다.")

    normalized: dict[str, str] = {}
    for field in RESULT_FIELDS:
        value = payload.get(field)
        if value is None or value == "":
            normalized[field] = "확인되지 않음"
        elif isinstance(value, str):
            normalized[field] = value
        else:
            normalized[field] = json.dumps(value, ensure_ascii=False)
    return normalized


def create_isolated_workdir(project_root: Path) -> Path:
    """Create a temporary working directory outside the repository for the general baseline run."""
    project_root = project_root.resolve()
    temp_dir = Path(tempfile.mkdtemp(prefix="office-blue-ab-test-b-", dir=tempfile.gettempdir())).resolve()
    if _is_within_directory(temp_dir, project_root):
        raise RuntimeError("isolated working directory must stay outside the repository")
    return temp_dir


def _is_within_directory(path: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath([str(path), str(parent)]) == str(parent)
    except ValueError:
        return False


def build_execution_plan(project_root: Path, thread_payload: dict[str, Any], model: str, reasoning_effort: str) -> tuple[dict[str, Any], Path]:
    """Build the A/B execution configuration while keeping B isolated from repo instruction files."""
    project_root = project_root.resolve()
    skill_paths = detect_skill_paths(project_root, thread_payload)
    skill_prompt = build_analysis_prompt(project_root, thread_payload, mode="skill", skill_paths=skill_paths)
    general_prompt = build_analysis_prompt(project_root, thread_payload, mode="general", skill_paths=[])
    isolated_cwd = create_isolated_workdir(project_root)

    plan = {
        "with_skill": {
            "label": "with_skill",
            "cwd": str(project_root),
            "prompt": skill_prompt,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "skill_paths": [path.relative_to(project_root).as_posix() for path in skill_paths],
            "skill_context": "enabled",
        },
        "general": {
            "label": "general",
            "cwd": str(isolated_cwd),
            "prompt": general_prompt,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "skill_paths": [],
            "skill_context": "disabled",
        },
    }
    return plan, isolated_cwd


def run_ab_test(
    thread_payload: dict[str, Any],
    model: str = DEFAULT_MODEL,
    reasoning_effort: str = DEFAULT_REASONING_EFFORT,
) -> dict[str, Any]:
    """Run the skill-enabled and general prompts through the existing Codex CLI pattern."""
    total_started = time.perf_counter()
    project_root = PROJECT_ROOT.resolve()
    plan, isolated_cwd = build_execution_plan(project_root, thread_payload, model, reasoning_effort)

    codex_binary = resolve_codex_binary()

    with tempfile.TemporaryDirectory(prefix="office-blue-ab-test-", dir=tempfile.gettempdir()) as temp_dir:
        responses: dict[str, dict[str, str]] = {}
        elapsed_by_label: dict[str, float] = {}
        try:
            for label, config in (("with_skill", plan["with_skill"]), ("general", plan["general"])):
                run_started = time.perf_counter()
                output_path = Path(temp_dir) / f"{label}.txt"

                command = build_codex_exec_command(
                    prompt=config["prompt"],
                    model=model,
                    reasoning_effort=reasoning_effort,
                    output_path=output_path,
                    skip_git_repo_check=label == "general",
                    codex_binary=codex_binary,
                )
                completed = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                    timeout=180,
                    cwd=Path(config["cwd"]),
                )
                if completed.returncode != 0 and reasoning_effort and _looks_like_unsupported_config_override(completed.stderr, completed.stdout):
                    fallback_command = build_codex_exec_command(
                        prompt=config["prompt"],
                        model=model,
                        reasoning_effort=reasoning_effort,
                        output_path=output_path,
                        use_config_override=False,
                        skip_git_repo_check=label == "general",
                        codex_binary=codex_binary,
                    )
                    completed = subprocess.run(
                        fallback_command,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        check=False,
                        timeout=180,
                        cwd=Path(config["cwd"]),
                    )
                if completed.returncode != 0:
                    detail = completed.stderr.strip() or completed.stdout.strip() or "unknown error"
                    raise RuntimeError(f"Codex 실행 실패 ({label}): {detail}")
                if output_path.exists():
                    raw_response = output_path.read_text(encoding="utf-8")
                else:
                    raw_response = completed.stdout.strip()
                responses[label] = normalize_result(raw_response)
                elapsed_by_label[label] = time.perf_counter() - run_started

            total_elapsed = time.perf_counter() - total_started
            print("[A/B Performance]")
            print(f"A with skill: {elapsed_by_label['with_skill']:.1f}s")
            print(f"B without skill: {elapsed_by_label['general']:.1f}s")
            print(f"total: {total_elapsed:.1f}s")
            return {
                "with_skill": responses["with_skill"],
                "general": responses["general"],
                "model": model,
                "reasoning_effort": reasoning_effort,
                "skill_paths": [path.relative_to(project_root).as_posix() for path in detect_skill_paths(project_root, thread_payload)],
                "execution_contexts": {
                    "with_skill": {"cwd": plan["with_skill"]["cwd"], "skill_context": plan["with_skill"]["skill_context"]},
                    "general": {"cwd": plan["general"]["cwd"], "skill_context": plan["general"]["skill_context"]},
                },
            }
        finally:
            shutil.rmtree(isolated_cwd, ignore_errors=True)
