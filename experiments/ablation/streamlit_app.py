from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import streamlit as st


ROOT = Path(__file__).resolve().parents[2]
ABLATION_DIR = Path(__file__).resolve().parent
RUNNER = ABLATION_DIR / "run.py"


def read_output(run_dir: Path, condition: str) -> object:
    folder = run_dir / condition
    result_path = folder / "result.json"
    output_path = folder / "output.txt"
    error_path = folder / "error.txt"
    if result_path.is_file():
        return json.loads(result_path.read_text(encoding="utf-8"))
    if output_path.is_file():
        return output_path.read_text(encoding="utf-8")
    if error_path.is_file():
        return {"error": error_path.read_text(encoding="utf-8").strip()}
    return {"error": "결과 파일이 없습니다."}


def show_output(value: object) -> None:
    if isinstance(value, (dict, list)):
        st.json(value)
    else:
        st.code(str(value), language="text")


def main() -> None:
    st.set_page_config(page_title="Office Blue A/B", layout="wide")
    st.title("Skill A/B Test")
    st.caption("동일한 조건에서 Skill 미적용 baseline과 적용 treatment 결과를 비교합니다.")

    experiments = sorted(
        path for path in ABLATION_DIR.iterdir() if (path / "experiment.json").is_file()
    )
    if not experiments:
        st.error("실험 정의가 없습니다.")
        return

    experiment_dir = st.selectbox("실험", experiments, format_func=lambda path: path.name)
    config = json.loads((experiment_dir / "experiment.json").read_text(encoding="utf-8"))
    cases = [ROOT / path for path in config["cases"]]
    case_path = st.selectbox("합성 입력", cases, format_func=lambda path: path.name)

    st.json(json.loads(case_path.read_text(encoding="utf-8")), expanded=False)
    st.caption(
        f"model: {config['model']} · reasoning effort: {config['reasoning_effort']} · "
        f"treatment Skill: {config['treatment_skill']}"
    )

    if st.button("A/B 실행", type="primary"):
        with st.spinner("baseline과 treatment를 실행하고 있습니다..."):
            completed = subprocess.run(
                [sys.executable, str(RUNNER), experiment_dir.name, "--case", str(case_path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=700,
                check=False,
            )
        output_lines = completed.stdout.strip().splitlines()
        if not output_lines:
            st.error(completed.stderr.strip() or "실험 결과 경로를 확인할 수 없습니다.")
        else:
            st.session_state.ablation_run_dir = output_lines[-1]

    run_value = st.session_state.get("ablation_run_dir")
    if not run_value:
        return
    run_dir = Path(run_value)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    st.subheader("비교 결과")
    st.caption(f"run: {manifest['run_id']}")
    baseline, treatment = st.columns(2)
    with baseline:
        st.markdown("### Baseline · Skill 미적용")
        show_output(read_output(run_dir, "baseline"))
    with treatment:
        st.markdown(f"### Treatment · {config['treatment_skill']}")
        show_output(read_output(run_dir, "treatment"))


if __name__ == "__main__":
    main()
