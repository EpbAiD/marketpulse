#!/usr/bin/env bash
# Starts a small open AI model on this machine, inside a container.
# Free: it uses the job's own processor, with no outside AI service and no key.
# The first model in the list that can be fetched is used.
set -uo pipefail

docker run -d --name design-model -p 127.0.0.1:11434:11434 ollama/ollama >/dev/null || exit 1
for _ in $(seq 1 90); do
  curl -sf http://127.0.0.1:11434/api/version >/dev/null && break
  sleep 1
done

for model in ${DESIGN_MODELS:-qwen2.5:7b phi4-mini llama3.2:3b}; do
  if docker exec design-model ollama pull "$model" >/dev/null 2>&1; then
    echo "DESIGN_MODEL=$model" >> "$GITHUB_ENV"
    echo "Model ready: $model"
    exit 0
  fi
  echo "Could not fetch $model; trying the next one."
done
echo "No model could be fetched."
exit 1
