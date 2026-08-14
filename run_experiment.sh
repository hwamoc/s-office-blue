#!/bin/sh
set -eu

project_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$project_root"

exec python -m streamlit run experiments/ablation/skill_ab_test/streamlit_app.py "$@"
