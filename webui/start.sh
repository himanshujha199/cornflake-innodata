#!/usr/bin/env bash
# Start the web UI. Replay mode is forced, so no model is called and no API key is needed.
#   ./webui/start.sh                 listens on 127.0.0.1:8501 (use with a tunnel)
#   ADDRESS=0.0.0.0 ./webui/start.sh listens on all interfaces (Codespaces, containers)
cd "$(dirname "$0")/.."
export TASKFACTORY_LLM_BACKEND=replay TASKFACTORY_SOLVER=off
exec uv run --with "streamlit>=1.40" streamlit run webui/app.py \
  --server.address "${ADDRESS:-127.0.0.1}" --server.port "${PORT:-8501}" --server.headless true \
  --server.enableCORS false --server.enableXsrfProtection false --browser.gatherUsageStats false
