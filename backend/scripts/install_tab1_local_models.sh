#!/usr/bin/env bash
# Tab1 本地实时 ASR：下载 Systran CTranslate2 Whisper 权重供 faster-whisper 使用（不经由 FunASR ONNX）。
#
# 资源与版本（请在升级依赖时核对 HF 与 faster-whisper release）：
#   - huggingface_hub: 建议 >=0.23（脚本会尝试 pip 安装）
#   - faster-whisper: 后端 optional extra 见 pyproject.toml [local-asr]，建议 >=1.1.0
#   - 默认模型仓库: Systran/faster-whisper-tiny（~75MB 量级，适合 CPU smoke）
#   - 可改 HF_REPO / HF_PINNED_REVISION 做可复现快照；默认跟踪 main 的最新提交（生产请改固定 SHA）
#
# 手动下载（若自动脚本因网络/许可证失败）：
#   pip install 'huggingface_hub>=0.23'
#   huggingface-cli download Systran/faster-whisper-tiny \
#     --local-dir /path/to/backend/.cache/tab1-local-asr/faster-whisper-tiny \
#     --local-dir-use-symlinks False
# 然后在 backend/.env 设置 LOCAL_WHISPER_MODEL 为该目录绝对路径。
#
# 注意：需要系统 ffmpeg（解码浏览器 WebM/Opus）；磁盘随模型档变化；CPU int8 推理内存约数百 MB 起。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
CACHE_ROOT="${BACKEND_ROOT}/.cache/tab1-local-asr"
# 将 main 换成 HF 上固定 commit SHA 以锁定文件内容（示例见模型页 Commits）
DEFAULT_REV="${HF_PINNED_REVISION:-main}"

MODEL_KEY="${1:-tiny}"
case "${MODEL_KEY}" in
  tiny) HF_REPO="${HF_REPO:-Systran/faster-whisper-tiny}" ;;
  base) HF_REPO="${HF_REPO:-Systran/faster-whisper-base}" ;;
  small) HF_REPO="${HF_REPO:-Systran/faster-whisper-small}" ;;
  medium) HF_REPO="${HF_REPO:-Systran/faster-whisper-medium}" ;;
  *)
    echo "用法: $0 [tiny|base|small|medium]  或设置 HF_REPO=... 覆盖仓库" >&2
    exit 1
    ;;
esac

LOCAL_NAME="${HF_REPO##*/}"
DEST_DIR="${CACHE_ROOT}/${LOCAL_NAME}"

if [[ -n "${PYTHON:-}" ]]; then
  PY="${PYTHON}"
elif command -v python3.11 >/dev/null 2>&1; then
  PY="$(command -v python3.11)"
elif command -v python3.12 >/dev/null 2>&1; then
  PY="$(command -v python3.12)"
elif command -v python3.10 >/dev/null 2>&1; then
  PY="$(command -v python3.10)"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "未找到 python3；请设置 PYTHON=/path/to/python（建议 3.10+）" >&2
  exit 1
fi

echo "Using python: ${PY}"
"${PY}" -c "import sys; assert sys.version_info[:2] >= (3, 10), '需要 Python 3.10+（faster-whisper/typing 链路）'"

if ! "${PY}" -c "import huggingface_hub" 2>/dev/null; then
  echo "Installing huggingface_hub (user/site)…"
  "${PY}" -m pip install -q "huggingface_hub>=0.23.0"
fi

mkdir -p "${DEST_DIR}"

export HF_REPO
export DEFAULT_REV
export DEST_DIR

echo "Downloading ${HF_REPO} @ revision=${DEFAULT_REV} -> ${DEST_DIR}"
if ! "${PY}" - <<'PY'
from huggingface_hub import snapshot_download
import os

repo = os.environ["HF_REPO"]
rev = os.environ["DEFAULT_REV"]
dest = os.environ["DEST_DIR"]
snapshot_download(
    repo_id=repo,
    revision=rev,
    local_dir=dest,
    local_dir_use_symlinks=False,
)
print("ok", dest)
PY
then
  echo "自动下载失败（网络、HF 限流或 SSL）。请按本脚本顶部「手动下载」逐行执行，并把 LOCAL_WHISPER_MODEL 设为本地目录。" >&2
  exit 1
fi

ENV_FILE="${BACKEND_ROOT}/.env"

append_kv() {
  local key="$1"
  local val="$2"
  local file="$3"
  touch "${file}"
  if grep -q "^${key}=" "${file}" 2>/dev/null; then
    if [[ "$(uname -s)" == "Darwin" ]]; then
      sed -i '' "s|^${key}=.*|${key}=${val}|" "${file}"
    else
      sed -i "s|^${key}=.*|${key}=${val}|" "${file}"
    fi
  else
    printf '\n# Tab1 local ASR (install_tab1_local_models.sh)\n' >> "${file}"
    echo "${key}=${val}" >> "${file}"
  fi
}

# 写入绝对路径，避免从其它 cwd 启动 uvicorn 时解析失败
ABS_DEST="$(cd "${DEST_DIR}" && pwd)"
append_kv "LOCAL_WHISPER_MODEL" "${ABS_DEST}" "${ENV_FILE}"
append_kv "LOCAL_WHISPER_DEVICE" "cpu" "${ENV_FILE}"
append_kv "LOCAL_WHISPER_COMPUTE_TYPE" "int8" "${ENV_FILE}"

echo ""
echo "Done. 已更新 ${ENV_FILE}"
echo "LOCAL_WHISPER_MODEL=${ABS_DEST}"
echo "请在 backend 虚拟环境中执行: pip install -e \".[local-asr,dev]\""
echo "并确保已安装 ffmpeg（macOS: brew install ffmpeg；Debian: apt install ffmpeg）。"
