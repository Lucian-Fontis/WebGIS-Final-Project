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


async def test_tile_limits(client):
    for path in ("buildings/13/8192/0", "roads/10/20/-1", "private/9/1/2", "pois/23/1/2"):
        assert (await client.get(f"/api/v1/tiles/{path}.pbf")).status_code == 422
    assert (await client.get("/api/v1/tiles/buildings/5/1/1.pbf")).status_code == 204


async def test_tile_response(client, monkeypatch):
    from app import tiles

    monkeypatch.setattr(tiles, "render_tile", lambda *args: b"test-tile")
    response = await client.get("/api/v1/tiles/roads/10/833/521.pbf")
    assert response.headers["content-type"] == tiles.MVT
    assert response.content == b"test-tile"


@pytest.mark.parametrize("layer,xyz", [
    ("provinces", "6/52/32"),
    ("landuse", "14/13512/8026"),
    ("roads", "14/13510/8247"),
    ("pois", "14/13508/8250"),
    ("buildings", "14/13168/8194"),
    ("fire_events", "14/13415/8302"),
])
async def test_snapshot_tile(client, layer, xyz):
    """Check a populated tile per layer when the local dataset is installed."""
    from sqlalchemy import text

    with database.engine.connect() as conn:
        if not conn.scalar(text("SELECT to_regclass('catalog.imports')")):
            pytest.skip("Data migrations have not been applied")
        if not conn.scalar(text("SELECT 1 FROM catalog.imports WHERE layer=:layer"), {"layer": layer}):
            pytest.skip(f"{layer} has not been imported")

    response = await client.get(f"/api/v1/tiles/{layer}/{xyz}.pbf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.mapbox-vector-tile"
    assert layer.encode() in response.content
