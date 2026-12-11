#!/usr/bin/env bash
# Starts the vLLM OpenAI-compatible server on the model host (EC2, CPU only).
# Run on the model host:
#   export VLLM_API_KEY=<VLLM_API_KEY>
#   ./run_vllm.sh
#
# Port 8000 must be open ONLY to the app host's security group.
# The official CPU image's entrypoint is `vllm serve`, so the model name is
# passed as the first argument.
set -euo pipefail

: "${VLLM_API_KEY:?Set VLLM_API_KEY (use the same value as in the app .env file)}"
VLLM_CPU_IMAGE="${VLLM_CPU_IMAGE:-vllm/vllm-openai-cpu:latest-x86_64}"
MODEL="${VLLM_MODEL:-Qwen/Qwen2.5-0.5B-Instruct}"

docker rm -f vllm >/dev/null 2>&1 || true
docker run -d --name vllm --restart unless-stopped \
  -p 8000:8000 \
  --shm-size=2g \
  -e VLLM_CPU_KVCACHE_SPACE="${VLLM_CPU_KVCACHE_SPACE:-2}" \
  -v "$HOME/.cache/huggingface:/root/.cache/huggingface" \
  "$VLLM_CPU_IMAGE" \
  "$MODEL" \
  --served-model-name "$MODEL" \
  --max-model-len 2048 \
  --api-key "$VLLM_API_KEY"

echo "vLLM starting. Follow the logs with: docker logs -f vllm"
