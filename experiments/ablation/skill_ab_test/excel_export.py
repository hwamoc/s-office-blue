from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook

from .runner import RESULT_FIELDS


WITH_SKILL = "WITH_SKILL"
WITHOUT_SKILL = "WITHOUT_SKILL"
AB_HEADERS = [
    "exported_at",
    "source",
    "thread_id",
    "model",
    "reasoning",
    *RESULT_FIELDS,
]
LEGACY_EXTRA_COLUMN_COUNT = 4


class ABResultExcelRepository:
    """Append-only, atomically replaced Excel storage for A/B results."""

    def __init__(self, workbook_path: str | Path, repository_root: str | Path) -> None:
        self.repository_root = Path(repository_root).resolve()
        self.workbook_path = Path(workbook_path).resolve()
        if self.workbook_path.suffix.lower() != ".xlsx":
            raise ValueError("A/B export storage must be an .xlsx file.")
        try:
            self.workbook_path.relative_to(self.repository_root)
        except ValueError as error:
            raise ValueError("A/B export workbook must be inside the repository.") from error

    def append_result(
        self,
        sheet_name: str,
        source: str,
        thread_id: str,
        model: str,
        reasoning: str,
        result: dict[str, str],
    ) -> None:
        self.append_results(
            [(sheet_name, source, thread_id, model, reasoning, result)]
        )

    def append_results(
        self,
        results: list[tuple],
    ) -> None:
        if not results:
            return
        workbook = self._load_or_create()
        exported_at = datetime.now(timezone.utc).isoformat()
        try:
            for sheet_name, source, thread_id, model, reasoning, result in results:
                if sheet_name not in {WITH_SKILL, WITHOUT_SKILL}:
                    raise ValueError(f"Unsupported A/B export sheet: {sheet_name}")
                if tuple(result) != RESULT_FIELDS:
                    raise ValueError(
                        "A/B result does not match the required eight-field schema."
                    )
                row = [
                        exported_at,
                        source,
                        thread_id,
                        model,
                        reasoning,
                        *(result[field] for field in RESULT_FIELDS),
                    ]
                current_headers = [cell.value for cell in workbook[sheet_name][1]]
                if len(current_headers) == len(AB_HEADERS) + LEGACY_EXTRA_COLUMN_COUNT:
                    row.extend([None] * LEGACY_EXTRA_COLUMN_COUNT)
                workbook[sheet_name].append(row)
            self._atomic_replace(workbook)
        finally:
            workbook.close()

    def _load_or_create(self):
        if self.workbook_path.exists():
            workbook = load_workbook(self.workbook_path)
        else:
            workbook = Workbook()
            workbook.remove(workbook.active)
        for sheet_name in (WITH_SKILL, WITHOUT_SKILL):
            if sheet_name not in workbook.sheetnames:
                sheet = workbook.create_sheet(sheet_name)
                sheet.append(AB_HEADERS)
                sheet.freeze_panes = "A2"
                sheet.auto_filter.ref = f"A1:{_column_letter(len(AB_HEADERS))}1"
            else:
                current_headers = [cell.value for cell in workbook[sheet_name][1]]
                is_legacy_extended = (
                    current_headers[: len(AB_HEADERS)] == AB_HEADERS
                    and len(current_headers) == len(AB_HEADERS) + LEGACY_EXTRA_COLUMN_COUNT
                )
                if current_headers != AB_HEADERS and not is_legacy_extended:
                    workbook.close()
                    raise ValueError(
                        f"A/B workbook sheet '{sheet_name}' has an incompatible header."
                    )
        return workbook

    def _atomic_replace(self, workbook) -> None:
        self.workbook_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=f".{self.workbook_path.stem}.",
                suffix=".xlsx",
                dir=self.workbook_path.parent,
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
            workbook.save(temp_path)
            self._validate(temp_path)
            os.replace(temp_path, self.workbook_path)
            temp_path = None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def _validate(path: Path) -> None:
        candidate = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet_name in (WITH_SKILL, WITHOUT_SKILL):
                if sheet_name not in candidate.sheetnames:
                    raise ValueError(f"A/B workbook is missing sheet: {sheet_name}")
                current_headers = [cell.value for cell in candidate[sheet_name][1]]
                is_legacy_extended = (
                    current_headers[: len(AB_HEADERS)] == AB_HEADERS
                    and len(current_headers) == len(AB_HEADERS) + LEGACY_EXTRA_COLUMN_COUNT
                )
                if current_headers != AB_HEADERS and not is_legacy_extended:
                    raise ValueError(
                        f"A/B workbook sheet '{sheet_name}' has an incompatible header."
                    )
        finally:
            candidate.close()


def _column_letter(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result
