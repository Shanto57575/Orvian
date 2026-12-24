"""Uploading, replacing and deleting policy documents."""

from collections.abc import Generator, Sequence

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import DeterministicEmbeddingClient, EmbeddingBatchResult, EmbeddingError
from app.api.v1.chat import get_embedding_client
from app.config import get_settings
from app.db.models import DocumentChunk, PolicyDocument
from app.documents.service import DocumentRetrievalService
from app.documents.upload import MAX_UPLOAD_BYTES
from app.main import app
from tests.factories import BusinessFixture, build_business_fixture, create_user_with_session

settings = get_settings()
URL = "/api/v1/documents"
FORM = {"title": "Travel Refunds", "category": "refunds", "effective_date": "2026-01-01"}
BODY = b"## Flights\n\nCancelled flights are refunded within 14 days.\n"
FRONTMATTER = (
    b"---\ndoc_key: DOC-TRAVEL\ntitle: Travel\ncategory: refunds\nversion: v2.0\n"
    b"effective_date: 2026-02-01\n---\n"
)


@pytest.fixture(autouse=True)
def embedder() -> Generator[None, None, None]:
    app.dependency_overrides[get_embedding_client] = DeterministicEmbeddingClient
    yield
    app.dependency_overrides.pop(get_embedding_client, None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _upload(
    client: AsyncClient,
    token: str,
    body: bytes = BODY,
    *,
    name: str = "travel.md",
    content_type: str = "text/markdown",
    form: dict[str, str] | None = None,
) -> Response:
    return await client.post(
        URL,
        headers=_auth(token),
        files={"file": (name, body, content_type)},
        data=FORM if form is None else form,
    )


async def _keys(client: AsyncClient, token: str) -> list[str]:
    res = await client.get(URL, headers=_auth(token))
    return [d["doc_key"] for d in res.json()["documents"]]


@pytest.fixture
async def fix(db_session: AsyncSession) -> BusinessFixture:
    return await build_business_fixture(db_session)


async def test_uploaded_document_is_listed_and_can_be_cited_only_by_its_account(
    async_client: AsyncClient, db_session: AsyncSession, fix: BusinessFixture
) -> None:
    res = await _upload(async_client, fix.token_a)
    assert res.status_code == 201, res.text
    assert res.json()["doc_key"] == "DOC-TRAVEL-REFUNDS"
    assert res.json()["sections"] == 1
    assert await _keys(async_client, fix.token_a) == ["DOC-TRAVEL-REFUNDS"]
    assert await _keys(async_client, fix.token_b) == []

    for account, expected in ((fix.account_a, 1), (fix.account_b, 0)):
        service = DocumentRetrievalService(db_session, account, DeterministicEmbeddingClient())
        found = await service.search_documents(query="cancelled flights refunded 14 days")
        assert len(found.chunks) == expected


async def test_frontmatter_wins_over_the_form(
    async_client: AsyncClient, fix: BusinessFixture
) -> None:
    res = await _upload(async_client, fix.token_a, FRONTMATTER + BODY, form={})
    assert res.status_code == 201, res.text
    assert (res.json()["doc_key"], res.json()["version"]) == ("DOC-TRAVEL", "v2.0")


async def test_same_title_needs_replace_and_replacing_drops_old_sections(
    async_client: AsyncClient, db_session: AsyncSession, fix: BusinessFixture
) -> None:
    two_sections = BODY + b"\n## Hotels\n\nHotels are refunded in full.\n"
    assert (await _upload(async_client, fix.token_a, two_sections)).status_code == 201
    conflict = await _upload(async_client, fix.token_a)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "document_exists"
    res = await _upload(async_client, fix.token_a, form=FORM | {"replace": "true"})
    assert res.status_code == 201
    chunks = (await db_session.execute(select(DocumentChunk.section_title))).scalars().all()
    assert list(chunks) == ["Flights"]


@pytest.mark.parametrize(
    ("body", "name", "content_type", "message"),
    [
        (b"", "a.md", "text/markdown", "empty"),
        (b"  \n", "a.md", "text/markdown", "empty"),
        (b"%PDF-1.7", "a.pdf", "application/pdf", "Only .md and .txt"),
        (b"<script>", "a.md.html", "text/html", "Only .md and .txt"),
        (b"hello", "a.md", "application/pdf", "plain-text"),
        (b"PK\x03\x04\x00\x00", "a.md", "text/markdown", "not plain text"),
        ("caf\u00e9".encode("latin-1"), "a.md", "text/markdown", "UTF-8"),
        (b"a " * (MAX_UPLOAD_BYTES // 2 + 1), "a.md", "text/markdown", "at most 200 KB"),
        (b"a" * 20_000, "a.md", "text/markdown", "without spaces"),
        (b"## Only a heading", "a.md", "text/markdown", "no body"),
        (b"<!-- page: 99999999999 -->\nText.", "a.md", "text/markdown", "Page numbers"),
        (b"## S\n\nText.\n" * 201, "a.md", "text/markdown", "more than 200 sections"),
        (
            FRONTMATTER.replace(b"DOC-TRAVEL", b"../../etc") + BODY,
            "a.md",
            "text/markdown",
            "doc_key must look like",
        ),
        (FRONTMATTER.replace(b"refunds", b"secrets") + BODY, "a.md", "", "invalid category"),
    ],
    ids=[
        "empty",
        "blank",
        "pdf",
        "html",
        "wrong-type",
        "binary",
        "not-utf8",
        "too-large",
        "one-huge-word",
        "no-text",
        "huge-page-number",
        "too-many-sections",
        "path-as-key",
        "unknown-category",
    ],
)
async def test_unsafe_or_malformed_files_are_refused(
    async_client: AsyncClient,
    db_session: AsyncSession,
    fix: BusinessFixture,
    body: bytes,
    name: str,
    content_type: str,
    message: str,
) -> None:
    res = await _upload(async_client, fix.token_a, body, name=name, content_type=content_type)
    assert res.status_code == 422
    assert message in res.json()["detail"]
    assert (await db_session.execute(select(PolicyDocument.id))).first() is None


async def test_details_are_needed_without_frontmatter_and_cannot_add_fields(
    async_client: AsyncClient, fix: BusinessFixture
) -> None:
    res = await _upload(async_client, fix.token_a, form={"title": "Travel"})
    assert res.status_code == 422
    sneaky = FORM | {"title": "Travel\ndoc_key: DOC-OTHER\n---\n"}
    res = await _upload(async_client, fix.token_a, form=sneaky)
    assert res.status_code == 201
    assert res.json()["doc_key"].startswith("DOC-TRAVEL")
    assert "\n" not in res.json()["title"]


async def test_non_latin_titles_get_a_stable_key(
    async_client: AsyncClient, fix: BusinessFixture
) -> None:
    form = FORM | {"title": "\u09ab\u09c7\u09b0\u09a4 \u09a8\u09c0\u09a4\u09bf"}
    res = await _upload(async_client, fix.token_a, form=form)
    assert res.status_code == 201
    assert (await _upload(async_client, fix.token_a, form=form)).status_code == 409


async def test_demo_visitors_can_read_but_not_change_documents(
    async_client: AsyncClient, db_session: AsyncSession, fix: BusinessFixture
) -> None:
    assert (await _upload(async_client, fix.token_a)).status_code == 201
    demo, token = await create_user_with_session(
        db_session, settings.DEMO_USER_EMAIL, fix.account_a
    )
    demo.role = "demo"
    await db_session.commit()

    listed = (await async_client.get(URL, headers=_auth(token))).json()
    assert listed["can_edit"] is False
    assert len(listed["documents"]) == 1
    assert (await _upload(async_client, token)).status_code == 403
    res = await async_client.delete(f"{URL}/DOC-TRAVEL-REFUNDS", headers=_auth(token))
    assert res.status_code == 403


async def test_changes_need_a_verified_member_and_csrf(
    async_client: AsyncClient, db_session: AsyncSession, fix: BusinessFixture
) -> None:
    assert (await async_client.get(URL)).status_code == 401
    _, homeless = await create_user_with_session(db_session, "n@example.com", None)
    assert (await _upload(async_client, homeless)).status_code == 403
    _, unverified = await create_user_with_session(
        db_session, "u@example.com", fix.account_a, verified=False
    )
    assert (await _upload(async_client, unverified)).status_code == 403
    async_client.cookies.set(settings.SESSION_COOKIE_NAME, fix.token_a)
    res = await async_client.post(URL, files={"file": ("a.md", BODY)}, data=FORM)
    assert res.status_code == 403


async def test_delete_is_limited_to_the_account(
    async_client: AsyncClient, db_session: AsyncSession, fix: BusinessFixture
) -> None:
    await _upload(async_client, fix.token_a)
    url = f"{URL}/DOC-TRAVEL-REFUNDS"
    assert (await async_client.delete(url, headers=_auth(fix.token_b))).status_code == 404
    assert (await async_client.delete(url, headers=_auth(fix.token_a))).status_code == 204
    assert await _keys(async_client, fix.token_a) == []
    assert (await db_session.execute(select(DocumentChunk.id))).first() is None


async def test_nothing_is_stored_when_embedding_fails(
    async_client: AsyncClient, fix: BusinessFixture
) -> None:
    class Failing(DeterministicEmbeddingClient):
        async def embed_texts(self, texts: Sequence[str]) -> EmbeddingBatchResult:
            raise EmbeddingError("secret_detail")

    app.dependency_overrides[get_embedding_client] = Failing
    res = await _upload(async_client, fix.token_a)
    assert res.status_code == 503
    assert "secret_detail" not in res.text
    assert await _keys(async_client, fix.token_a) == []
