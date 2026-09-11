"""Tests for the create-only Notion Inbox writer.

Author: Leif Naess
"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from aios.services.notion_writer import NotionWriter
from aios.services.twitter import Bookmark


def _bm(**overrides: object) -> Bookmark:
    """Build a Bookmark, overriding selected fields."""
    base: dict[str, object] = {
        "id": "123",
        "text": "an interesting tweet about agents",
        "url": "https://x.com/user/status/123",
        "author_handle": "@user",
        "created_at": datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        "media_urls": ["https://pbs.twimg.com/123.jpg"],
    }
    base.update(overrides)
    return Bookmark(**base)  # type: ignore[arg-type]


def _writer() -> NotionWriter:
    return NotionWriter(api_key="secret", database_id="db-123")


class TestCreatePage:
    """create_page maps a Bookmark onto the Inbox schema and returns the id.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_post_401_on_the_wire_is_an_auth_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A real 401 through the page-create client raises NotionAuthError."""
        import httpx

        from aios.services import notion_writer
        from aios.services.notion_auth import NotionAuthError

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"code": "unauthorized"}, request=request)

        real_client = httpx.Client  # notion_writer.httpx is this same module object
        monkeypatch.setattr(
            notion_writer.httpx,
            "Client",
            lambda **kw: real_client(transport=httpx.MockTransport(handler)),
        )

        with pytest.raises(NotionAuthError, match="401"):
            await _writer().create_page(_bm())

    @pytest.mark.anyio
    async def test_builds_inbox_payload_and_returns_page_id(self) -> None:
        """Payload targets the Inbox DB with Name/URL/Date/Tags + body."""
        writer = _writer()
        writer._post_page = AsyncMock(return_value={"id": "new-page-id"})  # type: ignore[method-assign]

        page_id = await writer.create_page(_bm())

        assert page_id == "new-page-id"
        body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        assert body["parent"] == {"database_id": "db-123"}

        props = body["properties"]
        assert props["Name"]["title"][0]["text"]["content"] == (
            "an interesting tweet about agents"
        )
        assert props["URL"]["url"] == "https://x.com/user/status/123"
        assert props["Date"]["date"]["start"] == "2026-06-01T12:00:00+00:00"
        assert props["Tags"]["multi_select"] == [{"name": "X Bookmark"}]

    @pytest.mark.anyio
    async def test_media_urls_rendered_as_text_in_body(self) -> None:
        """Non-photo media (video/gif) appears as plain text, not an embed."""
        writer = _writer()
        writer._post_page = AsyncMock(return_value={"id": "p"})  # type: ignore[method-assign]

        await writer.create_page(_bm(media_urls=["https://pbs.twimg.com/v_thumb.jpg"]))

        body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        rendered = _all_block_text(body["children"])
        assert "https://pbs.twimg.com/v_thumb.jpg" in rendered
        # no image blocks — these are text-only media links
        assert all(block.get("type") != "image" for block in body["children"])

    @pytest.mark.anyio
    async def test_image_urls_rendered_as_image_blocks(self) -> None:
        """Photos become Notion external-image blocks, not text."""
        writer = _writer()
        writer._post_page = AsyncMock(return_value={"id": "p"})  # type: ignore[method-assign]

        await writer.create_page(_bm(media_urls=[], image_urls=["https://pbs.twimg.com/p.png"]))

        body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        image_blocks = [b for b in body["children"] if b.get("type") == "image"]
        assert len(image_blocks) == 1
        assert image_blocks[0]["image"]["external"]["url"] == "https://pbs.twimg.com/p.png"
        # the photo URL is NOT also dumped as text
        assert "https://pbs.twimg.com/p.png" not in _all_block_text(body["children"])

    @pytest.mark.anyio
    async def test_retries_without_image_embeds_on_400(self) -> None:
        """If Notion 400s a page with image blocks, retry with photos as text."""
        import httpx

        writer = _writer()
        request = httpx.Request("POST", "https://api.notion.com/v1/pages")
        response = httpx.Response(400, request=request, text="invalid image url")
        error = httpx.HTTPStatusError("400", request=request, response=response)
        writer._post_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=[error, {"id": "p"}]
        )

        page_id = await writer.create_page(
            _bm(media_urls=[], image_urls=["https://pbs.twimg.com/dead.jpg"])
        )

        assert page_id == "p"
        assert writer._post_page.await_count == 2
        retry_body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        # second attempt has no image blocks; the photo URL survives as text
        assert all(b.get("type") != "image" for b in retry_body["children"])
        assert "https://pbs.twimg.com/dead.jpg" in _all_block_text(retry_body["children"])

    @pytest.mark.anyio
    async def test_omits_date_when_created_at_missing(self) -> None:
        """A bookmark with no created_at produces no Date property."""
        writer = _writer()
        writer._post_page = AsyncMock(return_value={"id": "p"})  # type: ignore[method-assign]

        await writer.create_page(_bm(created_at=None))

        body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        assert "Date" not in body["properties"]

    @pytest.mark.anyio
    async def test_long_title_and_body_respect_notion_limits(self) -> None:
        """Title <= 200 chars; each rich_text run <= 2000 chars."""
        writer = _writer()
        writer._post_page = AsyncMock(return_value={"id": "p"})  # type: ignore[method-assign]

        await writer.create_page(_bm(text="x" * 5000, media_urls=[]))

        body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        title = body["properties"]["Name"]["title"][0]["text"]["content"]
        assert len(title) <= 200
        for block in body["children"]:
            for run in block["paragraph"]["rich_text"]:
                assert len(run["text"]["content"]) <= 2000

    @pytest.mark.anyio
    async def test_runs_respect_notion_utf16_length_with_emoji(self) -> None:
        """Notion counts length in UTF-16 units; emoji (astral) count as 2."""
        writer = _writer()
        writer._post_page = AsyncMock(return_value={"id": "p"})  # type: ignore[method-assign]

        # 1500 astral emoji = 3000 UTF-16 units but only 1500 code points;
        # a naive 2000-codepoint chunk would be 3000 units -> Notion 400.
        await writer.create_page(_bm(text="😀" * 1500, media_urls=[]))

        body = writer._post_page.await_args.args[0]  # type: ignore[union-attr]
        for block in body["children"]:
            for run in block["paragraph"]["rich_text"]:
                content = run["text"]["content"]
                utf16 = sum(2 if ord(c) > 0xFFFF else 1 for c in content)
                assert utf16 <= 2000


def _all_block_text(children: list[dict]) -> str:
    """Concatenate all rich_text content across paragraph blocks."""
    out: list[str] = []
    for block in children:
        for run in block.get("paragraph", {}).get("rich_text", []):
            out.append(run["text"]["content"])
    return "\n".join(out)
