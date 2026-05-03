# Persona RAG Backend

## Setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Test

```bash
pytest
```

## Tab1 realtime — local ASR (faster-whisper)

Tab1 WebSocket `/ws/realtime/audio` 使用 `SenseVoiceService`：**可选** `SENSEVOICE_*` HTTP 网关，否则在未配置远端时走后端自带的 **本地 faster-whisper**（浏览器 WebM/Opus 需系统 **ffmpeg**）。

1. Python **3.10+**，`pip install -e ".[local-asr,dev]"`
2. 下载权重并写入 `backend/.env`：
   ```bash
   chmod +x scripts/install_tab1_local_models.sh
   ./scripts/install_tab1_local_models.sh tiny
   ```
3. `uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`（自 `backend/` 目录）
