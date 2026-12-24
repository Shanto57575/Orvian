"""Response schemas for policy document management."""

from datetime import date

from pydantic import BaseModel


class DocumentSummary(BaseModel):
    doc_key: str
    title: str
    category: str
    version: str
    effective_date: date
    filename: str
    sections: int


class DocumentList(BaseModel):
    documents: list[DocumentSummary]
    can_edit: bool
    # True when this account's documents also answer visitors of the public demo.
    shown_in_public_demo: bool
