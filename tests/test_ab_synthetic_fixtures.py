from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = PROJECT_ROOT / "data" / "synthetic" / "ab_test_threads"
EXPECTED_FIELDS = (
    "발신자",
    "날짜",
    "Topic",
    "금액",
    "Business Impact",
    "Thread 진행 중 변경된 내용",
    "결정된 내용",
    "Open Item",
)
MESSAGE_FIELDS = (
    "message_id",
    "thread_id",
    "from",
    "to",
    "cc",
    "date",
    "subject",
    "body",
)


def load_scenarios() -> list[dict]:
    paths = sorted(FIXTURE_ROOT.glob("scenario_*.json"))
    assert [path.name for path in paths] == [
        f"scenario_{index:02d}.json" for index in range(1, 21)
    ]
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def test_all_synthetic_ab_fixtures_are_valid_json_with_required_schema() -> None:
    scenarios = load_scenarios()
    assert len(scenarios) == 20
    for index, scenario in enumerate(scenarios, start=1):
        assert scenario["scenario_id"] == f"scenario_{index:02d}"
        assert scenario["difficulty"] in {"easy", "medium", "hard"}
        assert isinstance(scenario["title"], str) and scenario["title"]
        assert tuple(scenario["expected"]) == EXPECTED_FIELDS
        assert isinstance(scenario["expected"]["Thread 진행 중 변경된 내용"], list)
        assert isinstance(scenario["expected"]["결정된 내용"], list)
        assert isinstance(scenario["expected"]["Open Item"], list)
        assert 4 <= len(scenario["messages"]) <= 7
        thread_ids = {message["thread_id"] for message in scenario["messages"]}
        assert len(thread_ids) == 1
        for message in scenario["messages"]:
            assert tuple(message) == MESSAGE_FIELDS
            assert isinstance(message["to"], list)
            assert isinstance(message["cc"], list)
            datetime.fromisoformat(message["date"])


def test_synthetic_ab_fixture_difficulty_distribution_is_5_10_5() -> None:
    counts = Counter(scenario["difficulty"] for scenario in load_scenarios())
    assert counts == {"easy": 5, "medium": 10, "hard": 5}
