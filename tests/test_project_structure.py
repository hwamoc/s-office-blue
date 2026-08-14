from __future__ import annotations

import importlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_main_and_experiment_streamlit_apps_import_independently() -> None:
    production = importlib.import_module("main_service.streamlit_app")
    experiment = importlib.import_module(
        "experiments.ablation.skill_ab_test.streamlit_app"
    )

    assert callable(production.main)
    assert callable(experiment.main)
    assert production.__file__ != experiment.__file__


def test_experiment_entrypoint_and_dev_skills_exist() -> None:
    assert (
        ROOT / "experiments" / "ablation" / "skill_ab_test" / "streamlit_app.py"
    ).is_file()
    assert (
        ROOT
        / "dev"
        / "05-ablation"
        / "work"
        / "skills"
        / "email-archive-agent"
        / "SKILL.md"
    ).is_file()
    assert (
        ROOT
        / "dev"
        / "05-ablation"
        / "work"
        / "skills"
        / "purchase-email-agent"
        / "SKILL.md"
    ).is_file()
