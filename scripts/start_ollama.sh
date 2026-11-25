#!/usr/bin/env bash
# Start the Ollama model server in the background and wait until it answers.
#   On the HPC (cloud bursting): runs Ollama from a Singularity container.
#   On a laptop with Ollama installed: runs it directly.
# Usage:  source scripts/start_ollama.sh        (then the model is at localhost:11434)
#         stop it later with:  pkill -f "ollama serve"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SIF="${OLLAMA_SIF:-/scratch/$USER/project/ollama_latest.sif}"
export OLLAMA_MODELS="${OLLAMA_MODELS:-/scratch/$USER/ollama_models}"
LOG="$PROJECT_DIR/ollama.log"

if curl -s http://localhost:11434/api/version >/dev/null 2>&1; then
    echo "Ollama is already running."
    return 0 2>/dev/null || exit 0
fi

if command -v ollama >/dev/null 2>&1 && [ ! -f "$SIF" ]; then
    ollama serve >"$LOG" 2>&1 &
elif [ -f "$SIF" ]; then
    mkdir -p "$OLLAMA_MODELS"
    singularity exec --nv "$SIF" ollama serve >"$LOG" 2>&1 &
else
    echo "Cannot find Ollama. On the HPC run: singularity pull $SIF docker://ollama/ollama"
    return 1 2>/dev/null || exit 1
fi

for i in $(seq 1 30); do
    if curl -s http://localhost:11434/api/version >/dev/null 2>&1; then
        echo "Ollama is running (log: $LOG)."
        return 0 2>/dev/null || exit 0
    fi
    sleep 2
done
echo "Ollama did not start. Look at $LOG for the reason."
return 1 2>/dev/null || exit 1
