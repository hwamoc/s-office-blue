# Purchase email review UI experiment

기존 단일 검토 화면과 A/B 비교 화면을 보관하는 실험 공간이다. 두 화면의 Skill 적용
경로는 `dev/02-purchase-review/work/purchase-email-agent/`의 동일한 개발 Skill 원본이다.

```powershell
streamlit run experiments/ablation/purchase-email-review/app.py --server.port 8502
```

- 기존 화면: `http://localhost:8502/`
- A/B 비교: `http://localhost:8502/ab_test`

A는 개발 Skill 전체를 사용하고 B는 Skill 문서 없이 동일 모델 설정으로 실행한다.
