from __future__ import annotations

import json
from pathlib import Path

from experiments.ablation.skill_ab_test.runner import RESULT_FIELDS, build_analysis_prompt
from experiments.ablation.skill_ab_test.synthetic_fixtures import load_synthetic_scenarios


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = PROJECT_ROOT / "data" / "synthetic" / "ab_test_threads"


def test_five_presentation_hard_fixtures_have_valid_schema_and_message_counts() -> None:
    paths = sorted(FIXTURE_ROOT.glob("presentation_hard_*.json"))
    assert [path.name for path in paths] == [
        f"presentation_hard_{index:02d}.json" for index in range(1, 6)
    ]
    for path in paths:
        fixture = json.loads(path.read_text(encoding="utf-8"))
        assert fixture["difficulty"] == "hard"
        assert 6 <= len(fixture["messages"]) <= 9
        assert tuple(fixture["expected"]) == RESULT_FIELDS


def test_ui_loader_includes_existing_and_presentation_fixtures() -> None:
    scenarios = load_synthetic_scenarios()
    assert len(scenarios) == 25
    assert sum(item.scenario_id.startswith("presentation_hard_") for item in scenarios) == 5


def test_presentation_expected_is_not_in_either_prompt() -> None:
    scenario = next(
        item for item in load_synthetic_scenarios()
        if item.scenario_id == "presentation_hard_01"
    )
    payload = scenario.thread.model_dump(mode="json")
    expected_json = json.dumps(scenario.expected, ensure_ascii=False, sort_keys=True)
    skill_prompt = build_analysis_prompt(PROJECT_ROOT, payload, "skill", [])
    general_prompt = build_analysis_prompt(PROJECT_ROOT, payload, "general", [])
    assert expected_json not in skill_prompt
    assert expected_json not in general_prompt
