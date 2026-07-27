import asyncio

import httpx

from vietmeet.api.main import app


async def request_health(headers: dict[str, str] | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.get("/health", headers=headers)


def test_health_endpoint() -> None:
    response = asyncio.run(request_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_untrusted_host_is_rejected() -> None:
    response = asyncio.run(request_health({"Host": "attacker.example"}))

    assert response.status_code == 400
    assert response.text == "Invalid host header"


def test_untrusted_browser_origin_is_rejected() -> None:
    response = asyncio.run(request_health({"Origin": "https://attacker.example"}))

    assert response.status_code == 403
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "error": {
            "code": "origin_not_allowed",
            "message": "The browser origin is not allowed.",
        }
    }
