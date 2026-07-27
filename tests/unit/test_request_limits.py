import asyncio
from collections.abc import AsyncIterator

import httpx
from fastapi import FastAPI, Request

from vietmeet.api.core.request_limits import RequestBodyLimitMiddleware


async def send_body(content: bytes | AsyncIterator[bytes]) -> tuple[httpx.Response, int]:
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware, max_body_bytes=5, path="/upload")
    handled = 0

    @app.post("/upload")
    async def upload(request: Request) -> dict[str, int]:
        nonlocal handled
        body = await request.body()
        handled += 1
        return {"size": len(body)}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post("/upload", content=content)
    return response, handled


def test_body_at_limit_reaches_endpoint() -> None:
    response, handled = asyncio.run(send_body(b"12345"))

    assert response.status_code == 200
    assert response.json() == {"size": 5}
    assert handled == 1


def test_chunked_body_above_limit_is_rejected_before_endpoint() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"123"
        yield b"456"

    response, handled = asyncio.run(send_body(chunks()))

    assert response.status_code == 413
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "request_too_large"
    assert handled == 0
