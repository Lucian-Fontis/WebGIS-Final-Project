import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError

from app import database
from app.main import app


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        yield api


async def test_postgis_is_available(client):
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "postgis": "ok"}


async def test_unavailable_database(client, monkeypatch):
    def unavailable():
        raise OperationalError("SELECT ...", {}, Exception("private details"))

    monkeypatch.setattr(database, "check_postgis", unavailable)
    response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "postgis": "unavailable"}


async def test_openapi(client):
    assert (await client.get("/docs")).status_code == 200
    paths = (await client.get("/openapi.json")).json()["paths"]
    responses = paths["/api/v1/health"]["get"]["responses"]
    assert {"200", "503"} <= responses.keys()


async def test_cors(client):
    for origin in [*database.settings.cors_origins, "https://outside.invalid"]:
        response = await client.options(
            "/api/v1/health",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        if origin in database.settings.cors_origins:
            assert response.headers["access-control-allow-origin"] == origin
        else:
            assert "access-control-allow-origin" not in response.headers
