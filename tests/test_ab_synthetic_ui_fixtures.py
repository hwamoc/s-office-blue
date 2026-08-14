from __future__ import annotations

import json
import shutil

from experiments.ablation.skill_ab_test.runner import build_execution_plan
from experiments.ablation.skill_ab_test.synthetic_fixtures import load_synthetic_scenarios


def test_loads_all_selectable_scenarios_across_all_difficulties() -> None:
    scenarios = load_synthetic_scenarios()
    assert len(scenarios) == 25
    assert {scenario.difficulty for scenario in scenarios} == {"easy", "medium", "hard"}
    assert all(scenario.scenario_id in scenario.label for scenario in scenarios)
    assert all(scenario.difficulty in scenario.label for scenario in scenarios)
    assert all(scenario.title in scenario.label for scenario in scenarios)


def test_only_messages_are_exposed_and_both_prompts_receive_same_thread(tmp_path) -> None:
    scenario = load_synthetic_scenarios()[0]
    payload = scenario.thread.model_dump(mode="json")
    project_root = tmp_path / "repo"
    project_root.mkdir()
    plan, isolated_cwd = build_execution_plan(project_root, payload, "same-model", "same-reasoning")
    try:
        expected_json = json.dumps(scenario.expected, ensure_ascii=False, sort_keys=True)
        payload_json = json.dumps(payload, ensure_ascii=False, indent=2)
        assert expected_json not in plan["with_skill"]["prompt"]
        assert expected_json not in plan["general"]["prompt"]
        assert payload_json in plan["with_skill"]["prompt"]
        assert payload_json in plan["general"]["prompt"]
    finally:
        shutil.rmtree(isolated_cwd)
