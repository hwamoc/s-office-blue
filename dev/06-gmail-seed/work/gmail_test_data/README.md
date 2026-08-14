# Gmail 테스트 메일 fixture 삽입 도구

이 디렉터리는 **테스트 전용**이다. A/B experiment Gmail adapter나 Codex Gmail
커넥터를 수정하지 않으며, 메일을 발송하지 않는다. `.eml` 원문을 Gmail API의
`users.messages.insert`로 인증된 테스트 mailbox에 넣는다.

Fixture는 `data/synthetic/gmail_threads/` 아래에 시나리오별로 4개씩 있다. 각 답장에는
직전 메시지를 가리키는 `In-Reply-To`, 전체 선행 체인을 담는 `References`, 동일한 기본
제목이 들어 있다. 삽입 시 첫 메시지에서 반환된 Gmail `threadId`도 후속 메시지에
전달해 스레드 결합 조건을 명시한다.

> 시나리오 본문에는 첨부를 언급하는 문장이 있지만, 제공된 실제 첨부파일은 없으므로
> fixture에도 첨부파일을 만들지 않았다.

## 1. 로컬 검증만 실행

프로젝트 루트에서 다음 명령을 실행한다. 기본 동작은 Gmail에 연결하지 않는 dry-run이다.

```bash
python dev/06-gmail-seed/work/gmail_test_data/insert_eml_threads.py
python -m unittest tests.test_gmail_eml_fixtures -v
```

## 2. Google OAuth 준비

실제 삽입 테스트를 할 때만 아래 작업을 한다.

1. Google Cloud Console에서 Gmail API를 활성화한다.
2. OAuth 동의 화면에 사용할 테스트 Gmail 계정을 테스트 사용자로 등록한다.
3. OAuth Client ID 유형을 `Desktop app`으로 만들고 client-secret JSON을 내려받는다.
4. 별도 가상환경을 만들고 테스트 도구 의존성을 설치한다.

```bash
python -m venv .venv-gmail-test
source .venv-gmail-test/bin/activate
python -m pip install -r dev/06-gmail-seed/work/gmail_test_data/requirements.txt
```

OAuth JSON과 생성되는 토큰은 비밀정보다. 저장소에 커밋하지 않는다. 이 프로젝트의
`.gitignore`가 없다면 프로젝트 밖 경로를 사용하는 것이 가장 안전하다.

## 3. 테스트 mailbox에 삽입

다음 명령은 실제로 mailbox를 변경한다. 반드시 테스트 계정으로 로그인한다.

```bash
python dev/06-gmail-seed/work/gmail_test_data/insert_eml_threads.py \
  --execute \
  --credentials /absolute/path/to/oauth-client.json \
  --token /absolute/path/to/gmail-test-token.json
```

브라우저 OAuth 승인이 끝나면 시나리오 3개가 각각 하나의 thread로 삽입된다. 기본적으로
`INBOX` 라벨을 붙인다. 받은편지함이 아닌 All Mail에만 넣으려면 `--no-inbox-label`을
추가한다. `Date` 헤더를 Gmail 내부 날짜로 사용하므로 2026년 시나리오 순서가 유지된다.

주의: 스크립트를 `--execute`로 다시 실행하면 같은 테스트 메일이 중복 삽입될 수 있다.
본 도구는 삭제 기능을 제공하지 않는다.
