from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Persona RAG Backend"
    app_env: str = "dev"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    deepinfra_api_key: str = ""
    deepinfra_embedding_base_url: str = "https://api.deepinfra.com/v1/openai/embeddings"
    deepinfra_embedding_model: str = "Qwen/Qwen3-Embedding-8B"
    deepinfra_embedding_fallback_model: str = "BAAI/bge-m3"

    deepinfra_chat_completions_url: str = "https://api.deepinfra.com/v1/openai/chat/completions"
    deepinfra_chat_model: str = "Qwen/Qwen3-Max"

    sensevoice_ws_url: str = ""
    sensevoice_http_url: str = ""
    sensevoice_model: str = ""

    #: 开源本地 ASR：HF 模型档位名（tiny/base/small…）或指向已下载的 CTranslate2 快照目录的绝对/相对路径
    local_whisper_model: str = ""
    #: 当 local_whisper_model 为相对路径时，先与此目录拼接（通常留空，由安装脚本写入绝对路径）
    local_whisper_models_root: str = ""
    local_whisper_device: str = "cpu"
    #: int8/float16/float32 等，参见 ctranslate2
    local_whisper_compute_type: str = "int8"

    docling_parse_url: str = ""
    chroma_path: str = "./data/chroma"
    #: Structured Data · 与用户上传文档原文（对齐 Kai 文件组磁盘留存）
    documents_storage_root: str = "./data/db_documents"
    #: Kai 对齐：每个结构化库一份 SQLite（Excel 导入）
    sqlite_databases_root: str = "./data/db_sqlite"
    contracts_snapshot_path: str = "./data/contracts/openapi.snapshot.json"
    contract_version: str = "0.1.0"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


settings = Settings()
