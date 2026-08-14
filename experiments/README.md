# Experiments

`ablation/`에는 다시 실행할 수 있는 실험 정의를 두고 `instances/`에는 매번 생성되는 입력,
baseline, treatment, 관찰 메모를 둔다. instance는 Git에 커밋하지 않는다.

서비스와 실험은 모두 `main_service/codex_runner.py`를 사용한다. 실험은 품질 점수나 통계적
유의성을 계산하지 않고 사람이 차이를 기록하는 exploratory 비교다.

`ablation/skill_ab_test/`는 Gmail 또는 development fixture thread를 같은 model/reasoning으로
실행하는 독립 Streamlit 실험이다. treatment는 `dev/05-ablation/work/skills/`의 Skill을
명시적으로 읽고 baseline은 repository 밖 임시 cwd에서 어떤 Skill 경로도 받지 않는다.
