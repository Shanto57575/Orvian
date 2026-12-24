"""A person's own company: create it, import its records, delete it."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.demo import is_demo_user
from app.auth.dependencies import require_verified_user, validate_csrf
from app.auth.limiter import limiter
from app.companies.csv_import import MAX_FILE_BYTES, parse_import
from app.companies.importer import counts, plan_import, save_import
from app.companies.service import (
    create_company,
    delete_company,
    has_other_members,
    lock_company,
    record_counts,
)
from app.db.models import Account, User
from app.db.session import get_db_session
from app.schemas.company import (
    CompanyCreate,
    CompanyDelete,
    CompanyInfo,
    CompanyStatus,
    ImportCounts,
    ImportIssue,
    ImportReport,
)

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_ISSUES_SHOWN = 50


async def _info(db: AsyncSession, user: User, account: Account) -> CompanyInfo:
    return CompanyInfo(
        name=account.name,
        currency=account.currency,
        is_demo=account.is_demo,
        can_manage=not account.is_demo and not is_demo_user(user),
        **await record_counts(db, account.id),
    )


async def _own_company(db: AsyncSession, user: User) -> Account:
    """The caller's company, locked. The demo company is never changed through the API."""
    if is_demo_user(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The demo account is read-only.")
    account = await lock_company(db, user.account_id) if user.account_id else None
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Create your company first.")
    if account.is_demo:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The demo company cannot be changed.")
    return account


@router.get("", response_model=CompanyStatus)
async def get_company(
    user: User = Depends(require_verified_user), db: AsyncSession = Depends(get_db_session)
) -> CompanyStatus:
    account = await db.get(Account, user.account_id) if user.account_id else None
    return CompanyStatus(company=await _info(db, user, account) if account else None)


@router.post(
    "",
    response_model=CompanyInfo,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limiter.limit("5/minute")), Depends(validate_csrf)],
)
async def create(
    data: CompanyCreate,
    user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> CompanyInfo:
    """Create a private company for a verified person who has none."""
    exists = HTTPException(status.HTTP_409_CONFLICT, "You already have a company.")
    if user.account_id is not None or is_demo_user(user):
        raise exists
    account = await create_company(db, user, name=data.name, currency=data.currency)
    if account is None:
        raise exists
    logger.info("company.created", extra={"account_id": str(account.id)})
    return await _info(db, user, account)


async def _read(file: UploadFile | None) -> bytes | None:
    # One byte over the limit is enough to know that the file is too large.
    return await file.read(MAX_FILE_BYTES + 1) if file is not None else None


@router.post(
    "/import",
    response_model=ImportReport,
    dependencies=[Depends(limiter.limit("20/minute")), Depends(validate_csrf)],
)
async def import_records(
    customers: Annotated[UploadFile | None, File()] = None,
    invoices: Annotated[UploadFile | None, File()] = None,
    payments: Annotated[UploadFile | None, File()] = None,
    save: Annotated[bool, Form()] = False,
    user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ImportReport:
    """Check CSV files and, with ``save=true`` and no problems, store all of their rows.

    Without ``save`` nothing is written: the report is the preview. The files are checked
    again when saving, because records may have changed in between.
    """
    if customers is None and invoices is None and payments is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose at least one file.")
    account = await _own_company(db, user)
    account_id = str(account.id)  # Read now: a rollback would expire it.
    parsed = parse_import(
        customers=await _read(customers),
        invoices=await _read(invoices),
        payments=await _read(payments),
        currency=account.currency,
    )
    plan = await plan_import(db, account, parsed)
    saved = save and not plan.issues
    if saved:
        await save_import(db, account, plan)
        await db.commit()
    else:
        await db.rollback()

    logger.info(
        "company.import",
        extra={"account_id": account_id, "saved": saved, "issues": len(plan.issues)},
    )
    return ImportReport(
        saved=saved,
        counts={file: ImportCounts(**count) for file, count in counts(plan).items()},
        issues=[ImportIssue.model_validate(i) for i in plan.issues[:MAX_ISSUES_SHOWN]],
        issue_count=len(plan.issues),
        notices=plan.notices,
    )


@router.post(
    "/delete",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(limiter.limit("5/minute")), Depends(validate_csrf)],
)
async def delete(
    data: CompanyDelete,
    user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Permanently delete the company with its records, documents and chats."""
    account = await _own_company(db, user)
    account_id: uuid.UUID = account.id
    if " ".join(data.name.split()) != account.name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "The name does not match your company."
        )
    if await has_other_members(db, account_id, user):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Other people use this company, so it cannot be deleted."
        )
    try:
        await delete_company(db, account_id)
    except IntegrityError as exc:  # e.g. a chat was saved at the same moment
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The company was in use. Please try again."
        ) from exc
    logger.info("company.deleted", extra={"account_id": str(account_id)})
