from __future__ import annotations

from pathlib import Path

from fastapi import Request

from app.core.settings import settings
from app.services.document_file_store import DocumentFileStore
from app.services.extraction_service import ExtractionService
from app.services.db_registry_service import DatabaseRegistryService
from app.services.sensevoice_service import SenseVoiceService
from app.state.runtime import AppRuntimeState

_sensevoice_service = SenseVoiceService()
_extraction_service = ExtractionService()
_document_file_store = DocumentFileStore(Path(settings.documents_storage_root))


def get_runtime_state(request: Request) -> AppRuntimeState:
    return request.app.state.runtime  # type: ignore[return-value]


def get_sensevoice_service() -> SenseVoiceService:
    return _sensevoice_service


def get_extraction_service() -> ExtractionService:
    return _extraction_service


def get_db_registry_service(request: Request) -> DatabaseRegistryService:
    return request.app.state.runtime.db_registry  # type: ignore[return-value]


def get_document_file_store() -> DocumentFileStore:
    return _document_file_store
