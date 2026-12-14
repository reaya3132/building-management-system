"""Documents of ANY entity - the flow every module repeats, on top of DocumentStorageService.

DocumentStorageService stores files and rows but never commits and knows nothing about who
may do what. This service adds the part that is the same for every module: the order of
storage and transaction (no row without its file, no file left behind), the audit trail
(which is also the record of who uploaded what), and the list with its uploader and links.

A module describes the owner of the documents and keeps its own rules::

    owner = DocumentOwner(entity_type="report_cycle", entity_id=7, storage_prefix="reports/3/7",
                          audit_entity="periodic_report", audit_entity_id=3, audit_details={"cycle_id": 7})
    docs = EntityDocumentService(db, user)
    await docs.upload(owner, files, before_save=check_again)   # commits
    await docs.delete(owner, document_id)                       # commits
    await docs.views(owner)

Access checks and locks belong to the module, before each call. ``before_save`` runs after
the files were stored (which can take long) and before the rows are written: the place to
lock the owner and check that it can still change.

``context_key`` (an existing column of ``documents``) places a document inside its owner,
e.g. a step of a process: "<process>.<step>". A document without a place has NULL. The key
means nothing here; ``views`` and ``counts`` can be narrowed to one.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.audit_log import AuditLog
from backend.models.document import Document
from backend.models.user import User
from backend.repositories.user_repository import UserRepository
from backend.services.audit_service import AuditService
from backend.services.document_storage import DocumentStorageService, StoredFile

logger = logging.getLogger(__name__)

MAX_FILES_PER_REQUEST = 10
FILE_NAME_MAX_LENGTH = 255     # documents.file_name
ANY_CONTEXT = object()         # every document of the owner, wherever it is placed


class DocumentEvent:
    """Audit actions, written on the module's own entity."""
    UPLOADED = "document_uploaded"
    DELETED = "document_deleted"
    STORAGE_DELETE_FAILED = "document_storage_delete_failed"


@dataclass(frozen=True)
class DocumentOwner:
    entity_type: str             # documents.entity_type / entity_id
    entity_id: int
    storage_prefix: str
    audit_entity: str            # whose history shows the uploads and deletions
    audit_entity_id: int
    audit_details: dict = field(default_factory=dict)


@dataclass
class DocumentView:
    document: Document
    uploaded_by: User | None
    uploaded_at: datetime

    @property
    def download_url(self) -> str:
        return DocumentStorageService.url(self.document.file_path, download_filename=self.document.file_name)

    @property
    def preview_url(self) -> str:
        """The same file without a forced download, for viewing inside the page."""
        return DocumentStorageService.url(self.document.file_path)


def document_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _fitting(stored: StoredFile) -> StoredFile:
    """The original name shortened to its column, extension kept."""
    if len(stored.original_name) <= FILE_NAME_MAX_LENGTH:
        return stored
    stem, ext = os.path.splitext(stored.original_name)
    return replace(stored, original_name=stem[:FILE_NAME_MAX_LENGTH - len(ext)] + ext)


class EntityDocumentService:
    def __init__(self, db: AsyncSession, user):
        self.db = db
        self.user = user
        self.storage = DocumentStorageService(db)
        self.audit = AuditService(db)

    async def _log(self, owner: DocumentOwner, event: str, details: dict) -> None:
        await self.audit.log_action(self.user.id, event, owner.audit_entity, str(owner.audit_entity_id),
                                    {**owner.audit_details, **details})

    # ── changes ──────────────────────────────────────────────────────────────

    async def upload(self, owner: DocumentOwner, files: list[UploadFile], *, context_key: str | None = None,
                     before_save: Callable[[], Awaitable[object]] | None = None) -> list[Document]:
        """Store every file, then write rows and audit together and commit. All or nothing:
        after any failure, a cancelled request included, the stored files are removed."""
        if not files:
            raise document_error(422, "file_required", "At least one file is required")
        if len(files) > MAX_FILES_PER_REQUEST:
            raise document_error(422, "too_many_files", f"At most {MAX_FILES_PER_REQUEST} files per request")
        stored = await self.storage.upload(files, prefix=owner.storage_prefix)
        try:
            if before_save is not None:
                await before_save()
            docs = await self.storage.add_documents([_fitting(s) for s in stored], entity_type=owner.entity_type,
                                                    entity_id=owner.entity_id, context_key=context_key)
            for doc in docs:
                await self._log(owner, DocumentEvent.UPLOADED, {
                    "document_id": doc.id, "file_name": doc.file_name, "context_key": context_key})
            await self.db.commit()      # now, not at the end of the request: a failure can still remove the files
        except (Exception, asyncio.CancelledError):
            await self._undo(stored)
            raise
        return docs

    async def _undo(self, stored: list[StoredFile]) -> None:
        """Roll back (a rollback error never replaces the original one), then remove the files."""
        try:
            await self.db.rollback()
        except Exception:  # noqa: BLE001
            logger.error("Rollback failed while undoing a document upload", exc_info=True)
        await self.storage.discard([s.path for s in stored])

    async def delete(self, owner: DocumentOwner, document_id: int) -> None:
        """Permanent: row and audit are committed first, the file is removed only then. A file
        that could not be removed is recorded in the audit log with its path."""
        doc = (await self.db.execute(select(Document).where(
            Document.id == document_id, Document.entity_type == owner.entity_type,
            Document.entity_id == owner.entity_id))).scalar_one_or_none()
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found")
        details = {"document_id": doc.id, "file_name": doc.file_name, "context_key": doc.context_key}
        paths = await self.storage.delete_documents([doc], owners={(owner.entity_type, owner.entity_id)})
        await self._log(owner, DocumentEvent.DELETED, details)
        await self.db.commit()
        failures = await self.storage.remove_files(paths)
        if not failures:
            return
        try:
            for path, _reason in failures:
                await self._log(owner, DocumentEvent.STORAGE_DELETE_FAILED, {**details, "file_path": path})
            await self.db.commit()
        except Exception:  # noqa: BLE001 - the document itself is already deleted
            logger.error("Could not record storage delete failures: %s", failures, exc_info=True)

    # ── reads ────────────────────────────────────────────────────────────────

    async def views(self, owner: DocumentOwner, *, context_key: object = ANY_CONTEXT) -> list[DocumentView]:
        """The owner's documents, newest first, with uploader and links."""
        stmt = select(Document).where(Document.entity_type == owner.entity_type,
                                      Document.entity_id == owner.entity_id)
        if context_key is not ANY_CONTEXT:
            stmt = stmt.where(Document.context_key == context_key)     # None = IS NULL
        docs = list((await self.db.execute(stmt.order_by(Document.uploaded_at.desc(), Document.id.desc()))).scalars())
        uploaders = await self._uploaders(owner) if docs else {}
        users = await UserRepository(self.db).users_by_id(uploaders.values())
        return [DocumentView(d, users.get(uploaders.get(d.id)), d.uploaded_at) for d in docs]

    async def _uploaders(self, owner: DocumentOwner) -> dict[int, int | None]:
        """Document id -> who uploaded it, from the audit entry written with the row."""
        rows = await self.db.execute(select(AuditLog.user_id, AuditLog.details).where(
            AuditLog.entity == owner.audit_entity, AuditLog.entity_id == str(owner.audit_entity_id),
            AuditLog.action == DocumentEvent.UPLOADED))
        result: dict[int, int | None] = {}
        for user_id, details in rows.all():
            try:
                result[int(json.loads(details or "{}")["document_id"])] = user_id
            except (KeyError, TypeError, ValueError):
                continue
        return result


async def document_counts(db: AsyncSession, entity_type: str, entity_ids: Iterable[int], *,
                          context_key: object = ANY_CONTEXT) -> dict[int, int]:
    """Documents per owner in one query; an owner without documents is missing from the result."""
    ids = set(entity_ids)
    if not ids:
        return {}
    stmt = select(Document.entity_id, func.count()).where(Document.entity_type == entity_type,
                                                          Document.entity_id.in_(ids))
    if context_key is not ANY_CONTEXT:
        stmt = stmt.where(Document.context_key == context_key)
    return {entity_id: n for entity_id, n in (await db.execute(stmt.group_by(Document.entity_id))).all()}
