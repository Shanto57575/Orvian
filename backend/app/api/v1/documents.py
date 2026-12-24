"""List, upload and delete the account's policy documents."""

import logging
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EmbeddingClient, EmbeddingError
from app.api.v1.chat import get_embedding_client
from app.auth.demo import is_demo_user
from app.auth.dependencies import require_verified_user, validate_csrf
from app.auth.limiter import limiter
from app.db.models import Account, DocumentChunk, PolicyDocument, User
from app.db.session import get_db_session
from app.documents.ingestion import ingest_policy_documents
from app.documents.schemas import PolicyCategory
from app.documents.upload import MAX_UPLOAD_BYTES, UploadDetails, parse_upload
from app.schemas.documents import DocumentList, DocumentSummary

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_DOCUMENTS_PER_ACCOUNT = 50


def require_document_editor(user: User = Depends(require_verified_user)) -> User:
    """Members of an account may change its documents; the shared demo user may only read.

    A demo visitor who could upload would be writing text that other visitors' answers quote.
    """
    if is_demo_user(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The demo account is read-only.")
    if user.account_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Create your company first.")
    return user


async def _list(db: AsyncSession, user: User) -> list[DocumentSummary]:
    rows = await db.execute(
        select(PolicyDocument, func.count(DocumentChunk.id))
        .outerjoin(
            DocumentChunk,
            (DocumentChunk.document_id == PolicyDocument.id)
            & (DocumentChunk.account_id == PolicyDocument.account_id),
        )
        .where(PolicyDocument.account_id == user.account_id)
        .group_by(PolicyDocument.id)
        .order_by(PolicyDocument.title)
    )
    return [
        DocumentSummary(
            doc_key=doc.doc_key,
            title=doc.title,
            category=doc.category,
            version=doc.version,
            effective_date=doc.effective_date,
            filename=doc.filename,
            sections=sections,
        )
        for doc, sections in rows
    ]


@router.get("", response_model=DocumentList)
async def list_documents(
    user: User = Depends(require_verified_user), db: AsyncSession = Depends(get_db_session)
) -> DocumentList:
    """The policy documents answers can cite."""
    account = await db.get(Account, user.account_id) if user.account_id else None
    if account is None:
        return DocumentList(documents=[], can_edit=False, shown_in_public_demo=False)
    return DocumentList(
        documents=await _list(db, user),
        can_edit=not is_demo_user(user),
        shown_in_public_demo=account.is_demo,
    )


@router.post(
    "",
    response_model=DocumentSummary,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limiter.limit("10/minute")), Depends(validate_csrf)],
)
async def upload_document(
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form(max_length=200)] = None,
    category: Annotated[PolicyCategory | None, Form()] = None,
    version: Annotated[str, Form(max_length=20)] = "v1.0",
    effective_date: Annotated[date | None, Form()] = None,
    replace: Annotated[bool, Form()] = False,
    user: User = Depends(require_document_editor),
    db: AsyncSession = Depends(get_db_session),
    embedder: EmbeddingClient = Depends(get_embedding_client),
) -> DocumentSummary:
    """Add a ``.md`` or ``.txt`` policy, or a new version of one with ``replace=true``."""
    assert user.account_id is not None
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        document = parse_upload(
            raw,
            filename=file.filename,
            content_type=file.content_type,
            details=UploadDetails(title, category, version, effective_date),
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    keys = set(
        (
            await db.execute(
                select(PolicyDocument.doc_key).where(PolicyDocument.account_id == user.account_id)
            )
        ).scalars()
    )
    exists = HTTPException(
        status.HTTP_409_CONFLICT,
        {
            "code": "document_exists",
            "message": f"A document named {document.doc_key} already exists. Replace it, or use "
            "another title.",
        },
    )
    if document.doc_key in keys and not replace:
        raise exists
    if document.doc_key not in keys and len(keys) >= MAX_DOCUMENTS_PER_ACCOUNT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"An account can hold {MAX_DOCUMENTS_PER_ACCOUNT} documents. Delete one first.",
        )

    try:
        summary = await ingest_policy_documents(
            db, account_id=user.account_id, embedder=embedder, documents=[document]
        )
        await db.commit()
    except EmbeddingError as exc:
        await db.rollback()
        logger.warning("document.embedding_failed", extra={"error_code": exc.code})
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Document indexing is temporarily unavailable. Please try again shortly.",
        ) from exc
    except IntegrityError as exc:  # The same document was uploaded twice at once.
        await db.rollback()
        raise exists from exc

    logger.info(
        "document.uploaded",
        extra={
            "account_id": str(user.account_id),
            "user_id": str(user.id),
            "doc_key": document.doc_key,
            "chunks": summary.chunks_written,
            "embedding_tokens": summary.embedding_tokens,
        },
    )
    return DocumentSummary(
        doc_key=document.doc_key,
        title=document.title,
        category=document.category,
        version=document.version,
        effective_date=document.effective_date,
        filename=document.filename,
        sections=len(document.chunks),
    )


@router.delete(
    "/{doc_key}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(validate_csrf)],
)
async def delete_document(
    doc_key: str,
    user: User = Depends(require_document_editor),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Permanently delete one document, so answers can no longer cite it."""
    document_id = (
        await db.execute(
            select(PolicyDocument.id).where(
                PolicyDocument.account_id == user.account_id, PolicyDocument.doc_key == doc_key
            )
        )
    ).scalar_one_or_none()
    if document_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.account_id == user.account_id, DocumentChunk.document_id == document_id
        )
    )
    await db.execute(
        delete(PolicyDocument).where(
            PolicyDocument.account_id == user.account_id, PolicyDocument.id == document_id
        )
    )
    await db.commit()
    logger.info(
        "document.deleted",
        extra={
            "account_id": str(user.account_id),
            "user_id": str(user.id),
            "doc_key": doc_key,
        },
    )
