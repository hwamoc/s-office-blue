from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import EmailMessage, EmailThread


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SYNTHETIC_FIXTURE_ROOT = PROJECT_ROOT / "data" / "synthetic" / "ab_test_threads"


@dataclass(frozen=True)
class SyntheticScenario:
    scenario_id: str
    difficulty: str
    title: str
    thread: EmailThread
    expected: dict[str, Any]

    @property
    def label(self) -> str:
        return f"{self.scenario_id} · [{self.difficulty}] {self.title}"


def load_synthetic_scenarios(
    fixture_root: Path = SYNTHETIC_FIXTURE_ROOT,
) -> list[SyntheticScenario]:
    return [load_synthetic_scenario(path) for path in sorted(fixture_root.glob("*.json"))]


def load_synthetic_scenario(path: Path) -> SyntheticScenario:
    payload = json.loads(path.read_text(encoding="utf-8"))
    messages = [
        EmailMessage(
            message_id=item["message_id"],
            thread_id=item["thread_id"],
            sender=item["from"],
            recipients=item["to"],
            cc=item["cc"],
            sent_at=item["date"],
            subject=item["subject"],
            body_text=item["body"],
        )
        for item in payload["messages"]
    ]
    thread = EmailThread(
        thread_id=messages[0].thread_id,
        messages=messages,
        source_type="test_fixture",
    )
    return SyntheticScenario(
        scenario_id=payload["scenario_id"],
        difficulty=payload["difficulty"],
        title=payload["title"],
        thread=thread,
        expected=payload["expected"],
    )
