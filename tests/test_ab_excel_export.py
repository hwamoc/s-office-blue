from __future__ import annotations

from openpyxl import load_workbook

from experiments.ablation.skill_ab_test.excel_export import (
    AB_HEADERS,
    ABResultExcelRepository,
    WITHOUT_SKILL,
    WITH_SKILL,
)
from experiments.ablation.skill_ab_test.runner import RESULT_FIELDS


def result(prefix: str) -> dict[str, str]:
    return {field: f"{prefix}-{field}" for field in RESULT_FIELDS}


def test_export_creates_workbook_and_separate_ab_sheets(tmp_path) -> None:
    workbook_path = tmp_path / "artifacts" / "archive_ab_results.xlsx"
    repository = ABResultExcelRepository(workbook_path, tmp_path)

    repository.append_result(
        WITH_SKILL, "Development fixtures", "thread-1", "gpt-5.4-mini", "low", result("A")
    )

    assert workbook_path.exists()
    workbook = load_workbook(workbook_path, data_only=True)
    try:
        assert workbook.sheetnames == [WITH_SKILL, WITHOUT_SKILL]
        assert [cell.value for cell in workbook[WITH_SKILL][1]] == AB_HEADERS
        assert workbook[WITH_SKILL].max_row == 2
        assert workbook[WITHOUT_SKILL].max_row == 1
        row = list(workbook[WITH_SKILL].iter_rows(min_row=2, max_row=2, values_only=True))[0]
        values = dict(zip(AB_HEADERS, row))
        assert values["source"] == "Development fixtures"
        assert values["thread_id"] == "thread-1"
        assert values["model"] == "gpt-5.4-mini"
        assert values["reasoning"] == "low"
        assert values["exported_at"]
        for field in RESULT_FIELDS:
            assert values[field] == f"A-{field}"
    finally:
        workbook.close()


def test_export_appends_without_overwriting_existing_rows(tmp_path) -> None:
    workbook_path = tmp_path / "archive_ab_results.xlsx"
    repository = ABResultExcelRepository(workbook_path, tmp_path)

    repository.append_result(
        WITH_SKILL, "Development fixtures", "thread-1", "gpt-5.4-mini", "low", result("A1")
    )
    repository.append_result(
        WITH_SKILL, "Development fixtures", "thread-2", "gpt-5.4-mini", "low", result("A2")
    )
    repository.append_result(
        WITHOUT_SKILL, "Development fixtures", "thread-1", "gpt-5.4-mini", "low", result("B1")
    )

    workbook = load_workbook(workbook_path, data_only=True)
    try:
        assert workbook[WITH_SKILL].max_row == 3
        assert workbook[WITHOUT_SKILL].max_row == 2
        assert workbook[WITH_SKILL].cell(2, AB_HEADERS.index("Topic") + 1).value == "A1-Topic"
        assert workbook[WITH_SKILL].cell(3, AB_HEADERS.index("Topic") + 1).value == "A2-Topic"
        assert workbook[WITHOUT_SKILL].cell(2, AB_HEADERS.index("Topic") + 1).value == "B1-Topic"
    finally:
        workbook.close()


def test_export_both_appends_each_result_to_its_own_sheet(tmp_path) -> None:
    workbook_path = tmp_path / "archive_ab_results.xlsx"
    repository = ABResultExcelRepository(workbook_path, tmp_path)

    repository.append_results(
        [
            (WITH_SKILL, "Development fixtures", "thread-1", "gpt-5.4-mini", "low", result("A")),
            (WITHOUT_SKILL, "Development fixtures", "thread-1", "gpt-5.4-mini", "low", result("B")),
        ]
    )

    workbook = load_workbook(workbook_path, data_only=True)
    try:
        assert workbook[WITH_SKILL].max_row == 2
        assert workbook[WITHOUT_SKILL].max_row == 2
        for sheet_name, prefix in ((WITH_SKILL, "A"), (WITHOUT_SKILL, "B")):
            values = dict(
                zip(
                    AB_HEADERS,
                    next(workbook[sheet_name].iter_rows(min_row=2, max_row=2, values_only=True)),
                )
            )
            assert [values[field] for field in RESULT_FIELDS] == [
                f"{prefix}-{field}" for field in RESULT_FIELDS
            ]
    finally:
        workbook.close()
