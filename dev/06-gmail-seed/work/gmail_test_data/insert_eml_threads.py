#!/usr/bin/env python3
"""TEST ONLY: validate or insert RFC 5322 fixtures into an OAuth Gmail mailbox.

The default mode is read-only and performs local validation. Gmail is modified only
when --execute is explicitly supplied.
"""

from __future__ import annotations

import argparse
import base64
import sys
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_FIXTURE_ROOT = PROJECT_ROOT / "data" / "synthetic" / "gmail_threads"
REQUIRED_HEADERS = ("Message-ID", "Date", "From", "To", "Subject")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="TEST ONLY: validate .eml fixtures or insert them as Gmail threads."
    )
    parser.add_argument(
        "--fixture-root",
        type=Path,
        default=DEFAULT_FIXTURE_ROOT,
        help=f"Scenario directory root (default: {DEFAULT_FIXTURE_ROOT})",
    )
    parser.add_argument(
        "--credentials",
        type=Path,
        help="OAuth Desktop app client-secret JSON (required with --execute).",
    )
    parser.add_argument(
        "--token",
        type=Path,
        default=PROJECT_ROOT / ".gmail-test-token.json",
        help="OAuth token cache path (default: project-local .gmail-test-token.json).",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually insert messages. Without this flag, only local validation runs.",
    )
    parser.add_argument(
        "--no-inbox-label",
        action="store_true",
        help="Insert into All Mail without applying the INBOX label.",
    )
    return parser.parse_args()


def normalized_subject(subject: str) -> str:
    value = subject.strip()
    while value.lower().startswith("re:"):
        value = value[3:].strip()
    return value


def load_scenarios(fixture_root: Path) -> list[tuple[Path, list[tuple[Path, bytes, Any]]]]:
    if not fixture_root.is_dir():
        raise ValueError(f"Fixture root does not exist: {fixture_root}")

    scenarios: list[tuple[Path, list[tuple[Path, bytes, Any]]]] = []
    seen_message_ids: set[str] = set()
    for scenario_dir in sorted(path for path in fixture_root.iterdir() if path.is_dir()):
        files = sorted(scenario_dir.glob("*.eml"))
        if len(files) != 4:
            raise ValueError(f"{scenario_dir.name}: expected 4 .eml files, found {len(files)}")

        messages: list[tuple[Path, bytes, Any]] = []
        prior_ids: list[str] = []
        root_subject: str | None = None
        for index, path in enumerate(files):
            raw = path.read_bytes()
            message = BytesParser(policy=policy.default).parsebytes(raw)
            missing = [header for header in REQUIRED_HEADERS if not message.get(header)]
            if missing:
                raise ValueError(f"{path}: missing required headers: {', '.join(missing)}")

            message_id = str(message["Message-ID"])
            if message_id in seen_message_ids:
                raise ValueError(f"{path}: duplicate Message-ID {message_id}")
            seen_message_ids.add(message_id)

            subject = normalized_subject(str(message["Subject"]))
            if root_subject is None:
                root_subject = subject
            elif subject != root_subject:
                raise ValueError(f"{path}: Subject does not match the thread root")

            if index == 0:
                if message.get("In-Reply-To") or message.get("References"):
                    raise ValueError(f"{path}: root message must not have reply headers")
            else:
                if str(message.get("In-Reply-To", "")) != prior_ids[-1]:
                    raise ValueError(f"{path}: In-Reply-To must point to the previous message")
                references = str(message.get("References", "")).split()
                if references != prior_ids:
                    raise ValueError(f"{path}: References must contain the complete prior chain")

            prior_ids.append(message_id)
            messages.append((path, raw, message))
        scenarios.append((scenario_dir, messages))

    if len(scenarios) != 3:
        raise ValueError(f"Expected 3 scenario directories, found {len(scenarios)}")
    return scenarios


def gmail_service(credentials_path: Path, token_path: Path) -> Any:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "Google API packages are missing. Install dev/06-gmail-seed/work/gmail_test_data/requirements.txt."
        ) from exc

    scopes = ["https://www.googleapis.com/auth/gmail.insert"]
    credentials = None
    if token_path.exists():
        credentials = Credentials.from_authorized_user_file(str(token_path), scopes)
    if credentials and credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    if not credentials or not credentials.valid:
        if not credentials_path.is_file():
            raise ValueError(f"OAuth credentials file does not exist: {credentials_path}")
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
        credentials = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


def insert_scenarios(service: Any, scenarios: list[tuple[Path, list[tuple[Path, bytes, Any]]]], inbox: bool) -> None:
    for scenario_dir, messages in scenarios:
        gmail_thread_id: str | None = None
        for path, raw, _message in messages:
            body: dict[str, Any] = {
                "raw": base64.urlsafe_b64encode(raw).decode("ascii"),
            }
            if inbox:
                body["labelIds"] = ["INBOX"]
            if gmail_thread_id:
                body["threadId"] = gmail_thread_id
            result = (
                service.users()
                .messages()
                .insert(userId="me", body=body, internalDateSource="dateHeader")
                .execute()
            )
            gmail_thread_id = gmail_thread_id or result["threadId"]
            print(f"inserted {scenario_dir.name}/{path.name}")
        print(f"completed {scenario_dir.name}: 4 messages in one requested Gmail thread")


def main() -> int:
    args = parse_args()
    try:
        scenarios = load_scenarios(args.fixture_root.resolve())
        for scenario_dir, messages in scenarios:
            subject = messages[0][2]["Subject"]
            print(f"validated {scenario_dir.name}: {len(messages)} messages — {subject}")
        if not args.execute:
            print("dry-run complete: Gmail was not contacted or modified")
            return 0
        if args.credentials is None:
            raise ValueError("--credentials is required with --execute")
        service = gmail_service(args.credentials.resolve(), args.token.resolve())
        insert_scenarios(service, scenarios, inbox=not args.no_inbox_label)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
