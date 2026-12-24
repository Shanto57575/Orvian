"""Request and response schemas for a person's company."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.companies.service import CURRENCIES, clean_company_name


class CompanyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=300)
    currency: str

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return clean_company_name(value)

    @field_validator("currency")
    @classmethod
    def valid_currency(cls, value: str) -> str:
        if value not in CURRENCIES:
            raise ValueError("This currency is not supported.")
        return value


class CompanyDelete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Typed by the person, so a stray click cannot delete everything.
    name: str = Field(max_length=300)


class CompanyInfo(BaseModel):
    name: str
    currency: str
    is_demo: bool
    # False for the demo company: its records come from the seed script.
    can_manage: bool
    customers: int
    invoices: int
    payments: int


class CompanyStatus(BaseModel):
    company: CompanyInfo | None
    currencies: list[str] = list(CURRENCIES)


class ImportIssue(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    file: Literal["customers", "invoices", "payments"]
    row: int | None
    column: str | None
    message: str


class ImportCounts(BaseModel):
    new: int
    updated: int
    unchanged: int


class ImportReport(BaseModel):
    # True only when every row was stored.
    saved: bool
    counts: dict[Literal["customers", "invoices", "payments"], ImportCounts]
    # The first problems found; ``issue_count`` is how many there are.
    issues: list[ImportIssue]
    issue_count: int
    notices: list[str]
