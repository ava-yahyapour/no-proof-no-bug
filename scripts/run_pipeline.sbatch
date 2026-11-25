#!/bin/bash
# Run the pipeline as a background job on HPC cloud bursting (one A100).
# Submit from a terminal on the burst cluster (for example inside an OOD
# Jupyter session):   sbatch scripts/run_pipeline.sbatch
# Optional:           MODEL=qwen3.6:27b sbatch scripts/run_pipeline.sbatch
# Watch it:           squeue --me      and      tail -f results/logs/job_<id>.out
#SBATCH --job-name=evr-pipeline
#SBATCH --account=csci_ga_3033_91-2026fa
#SBATCH --partition=c12m85-a100-1
#SBATCH --gres=gpu:1
#SBATCH --time=04:00:00
#SBATCH --output=results/logs/job_%j.out

set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(pwd)}"
source /scratch/$USER/venv/bin/activate
MODEL="${MODEL:-qwen3.6:27b}"

# Several changes at once keep the GPU busy (an idle GPU is shut down after 20 minutes).
export OLLAMA_NUM_PARALLEL=4
source scripts/start_ollama.sh
ollama_pull() { singularity exec --nv /scratch/$USER/project/ollama_latest.sif ollama pull "$1"; }
ollama_pull "$MODEL"
python tests/fixtures/build_toy_cases.py
python experiments/run_pipeline.py --model "$MODEL" --workers 4 ${EXTRA_ARGS:-}
pkill -f "ollama serve" || true
