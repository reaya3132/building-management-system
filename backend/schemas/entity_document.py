"""A document of any entity, as listed by EntityDocumentService."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, field_serializer

from backend.schemas.task import to_utc_z
from backend.services.entity_document_service import DocumentView


class DocumentUser(BaseModel):
    id: int
    full_name: str


class EntityDocumentOut(BaseModel):
    """``preview_url`` and ``download_url`` are short-lived signed links: ask for the list
    again rather than keeping them."""
    id: int
    file_name: str | None = None
    preview_url: str
    download_url: str
    uploaded_at: datetime
    uploaded_by: DocumentUser | None = None

    _serialize_uploaded_at = field_serializer("uploaded_at")(staticmethod(to_utc_z))

    @classmethod
    def of(cls, view: DocumentView) -> "EntityDocumentOut":
        user = view.uploaded_by
        return cls(id=view.document.id, file_name=view.document.file_name, preview_url=view.preview_url,
                   download_url=view.download_url, uploaded_at=view.uploaded_at,
                   uploaded_by=DocumentUser(id=user.id, full_name=user.full_name) if user else None)
