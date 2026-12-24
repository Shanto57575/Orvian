"""Turn an uploaded policy file into a validated document, or refuse it.

Only plain-text ``.md`` and ``.txt`` files are accepted: nothing is executed, rendered or
unpacked. The text stays untrusted after upload; the model is told to ignore instructions
inside excerpts, and it can only reach read-only tools.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

from app.documents.chunker import has_frontmatter, parse_policy_markdown
from app.documents.schemas import ParsedPolicyDocument, PolicyCategory

MAX_UPLOAD_BYTES = 200_000
MAX_CHUNKS = 200
MAX_CHUNK_CHARS = 12_000
MAX_PAGE = 10_000
ALLOWED_EXTENSIONS = (".md", ".txt")
# Browsers disagree about Markdown; some send nothing or a generic type.
ALLOWED_CONTENT_TYPES = frozenset(
    {"", "text/markdown", "text/x-markdown", "text/plain", "application/octet-stream"}
)
# The shape of a citation ID ("DOC-REFUNDS#C04") and of its database column.
_DOC_KEY_RE = re.compile(r"DOC-[A-Z0-9](?:[A-Z0-9-]{0,48}[A-Z0-9])?")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_TITLE, _MAX_VERSION, _MAX_FILENAME = 200, 20, 120


class UploadError(ValueError):
    """The file or its details were refused; the message is safe to show to the user."""


@dataclass(frozen=True)
class UploadDetails:
    """Details typed in the form, used when the file has no frontmatter block of its own."""

    title: str | None = None
    category: PolicyCategory | None = None
    version: str = "v1.0"
    effective_date: date | None = None


def _one_line(text: str) -> str:
    return " ".join(_CONTROL_CHARS_RE.sub(" ", text).split())


def _safe_filename(filename: str | None) -> str:
    name = _one_line(PurePosixPath((filename or "").replace("\\", "/")).name)
    if not name.lower().endswith(ALLOWED_EXTENSIONS):
        raise UploadError("Only .md and .txt files can be uploaded.")
    if len(name) > _MAX_FILENAME:
        raise UploadError(f"The file name must be at most {_MAX_FILENAME} characters.")
    return name


def _decode(raw: bytes) -> str:
    if not raw.strip():
        raise UploadError("The file is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise UploadError(f"The file must be at most {MAX_UPLOAD_BYTES // 1000} KB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UploadError("The file must be plain text saved as UTF-8.") from exc
    if _CONTROL_CHARS_RE.search(text):
        raise UploadError("The file is not plain text.")
    return text


def _doc_key(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Z0-9]+", "-", ascii_title.upper()).strip("-")[:40].strip("-")
    return f"DOC-{slug or hashlib.sha256(title.encode()).hexdigest()[:10].upper()}"


def parse_upload(
    raw: bytes, *, filename: str | None, content_type: str | None, details: UploadDetails
) -> ParsedPolicyDocument:
    """Validate an uploaded file and split it into citable sections.

    Raises ``UploadError`` or ``DocumentParseError`` (both ``ValueError``).
    """
    name = _safe_filename(filename)
    if (content_type or "").split(";")[0].strip().lower() not in ALLOWED_CONTENT_TYPES:
        raise UploadError("Only plain-text files can be uploaded.")
    text = _decode(raw)

    if not has_frontmatter(text):
        title = _one_line(details.title or "")
        if not title or details.category is None or details.effective_date is None:
            raise UploadError("Enter a title, a category and an effective date for this file.")
        version = _one_line(details.version) or "v1.0"
        text = (
            f"---\ndoc_key: {_doc_key(title)}\ntitle: {title}\ncategory: {details.category}\n"
            f"version: {version}\neffective_date: {details.effective_date.isoformat()}\n---\n"
            f"{text}"
        )

    document = parse_policy_markdown(text, name)
    if not _DOC_KEY_RE.fullmatch(document.doc_key):
        raise UploadError(
            "doc_key must look like DOC-REFUNDS: capital letters, digits and dashes, "
            "at most 54 characters."
        )
    if len(document.title) > _MAX_TITLE:
        raise UploadError(f"The title must be at most {_MAX_TITLE} characters.")
    if len(document.version) > _MAX_VERSION:
        raise UploadError(f"The version must be at most {_MAX_VERSION} characters.")
    if len(document.chunks) > MAX_CHUNKS:
        raise UploadError(f"The document has more than {MAX_CHUNKS} sections. Split it up.")
    if any(len(chunk.content) > MAX_CHUNK_CHARS for chunk in document.chunks):
        raise UploadError("The document contains very long text without spaces.")
    if any(chunk.page_number > MAX_PAGE for chunk in document.chunks):
        raise UploadError(f"Page numbers must be at most {MAX_PAGE}.")
    return document
