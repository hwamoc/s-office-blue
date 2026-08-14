# 07 · Gmail MCP 경로 구분 문서

- 목적: OpenAI Gmail 커넥터와 별도 MCP의 오류를 구분하고 프로젝트가 사용하는 경로를 정확히 기록한다.
- 작업 위치: `dev/07-gmail-mcp-config-cleanup/`
- 승격 대상: `docs/gmail-mcp-troubleshooting.md`
- 완료 조건:
  - Office Blue가 `mcp__codex_apps__gmail_*`만 사용한다고 명시한다.
  - `mcp__gmail__*` 오류는 별도 MCP 경로의 오류임을 구분한다.
  - 별도 MCP가 없는 환경에서는 같은 이름 충돌이 발생하지 않음을 설명한다.
  - 프로젝트 문서에서 사용자의 전역 Codex 설정 변경을 요구하지 않는다.
