from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import analysis, database
from app.analysis import IntersectionRequest, measure_layer, validated_area
from app.layers import SOURCES

pytestmark = pytest.mark.anyio
URL = "/api/v1/analysis/intersect"


def box(west, south, east, north):
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def polygon(*rings):
    return {"type": "Polygon", "coordinates": list(rings)}


SAMPLE = polygon(box(114.584, -3.33, 114.586, -3.328))


@pytest.mark.parametrize("bad", [
    {"geometry": polygon([])},
    {"geometry": polygon([[1, 2], [2, 2], [3, 4], [0, 0]])},
    {"geometry": polygon(box(180, 1, 181, 2))},
    {"geometry": polygon(box(113, -91, 114, 1))},
    {"geometry": polygon(box("113", 1, 114, 2))},
    {"geometry": polygon([[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]])},
    {"geometry": polygon([[1, 1]] * 10001)},
    {"geometry": {"type": "Point", "coordinates": [114, 1]}},
    {"layers": []}, {"layers": ["buildings", "buildings"]},
    {"layers": ["unknown"]}, {"limit": 0}, {"limit": 5001}, {"offset": -1},
])
async def test_invalid_request(client, bad):
    r = await client.post(URL, json={"geometry": SAMPLE, **bad})
    assert r.status_code == 422


async def test_missing_layer_not_reported_as_zero(client, monkeypatch):
    monkeypatch.setattr(analysis, "imported_layers", lambda conn: {"roads"})
    r = await client.post(URL, json={"geometry": SAMPLE})
    assert r.status_code == 503
    assert "buildings" in r.json()["detail"]


async def test_sql_timeout(client, monkeypatch):
    class Timeout(Exception):
        sqlstate = "57014"

    def timeout(*args):
        raise OperationalError("private SQL", {}, Timeout())

    monkeypatch.setattr(analysis, "validated_area", timeout)
    r = await client.post(URL, json={"geometry": SAMPLE})
    assert r.status_code == 504
    assert "private" not in r.text


# Small fixtures exercise real PostGIS operations without writing to spatial.*.
def measure(conn, layer, shape, *wkts, **options):
    request = IntersectionRequest(geometry=shape, layers=[layer], **options)
    area = validated_area(conn, request.geometry)
    conn.execute(text("CREATE TEMP TABLE sample(id bigint, geom geometry) ON COMMIT DROP"))
    conn.execute(text("INSERT INTO sample VALUES (:id,ST_GeomFromText(:wkt,4326))"),
                 [{"id": i, "wkt": wkt} for i, wkt in enumerate(wkts, 1)])
    source = replace(SOURCES[layer], table="pg_temp.sample")
    return measure_layer(conn, source, area, request)


async def test_half_building_and_boundary_touch():
    with database.engine.connect() as conn:
        result = measure(conn, "buildings", polygon(box(110, 0, 110.001, 0.001)),
                         "POLYGON((110 0,110.002 0,110.002 0.001,110 0.001,110 0))",
                         "POLYGON((110.001 0,110.002 0,110.002 0.001,110.001 0.001,110.001 0))")
    assert result.count == 1 and result.feature_ids == [1]
    assert result.affected_area_m2 == pytest.approx(12309.07, abs=0.1)
    assert result.affected_area_ha == pytest.approx(1.230907, abs=0.00001)


async def test_road_crossing_hole_counted_once_and_endpoint_excluded():
    area = polygon(box(110, -0.01, 110.003, 0.01), box(110.001, -0.001, 110.002, 0.001))
    with database.engine.connect() as conn:
        result = measure(conn, "roads", area, "LINESTRING(109 0,111 0)", "LINESTRING(109 0,110 0)")
    assert result.count == 1 and result.feature_ids == [1]
    assert result.affected_length_m == pytest.approx(222.639, abs=0.001)


async def test_multipolygon_includes_boundary_points_and_pages_ids():
    area = {"type": "MultiPolygon", "coordinates": [
        [box(110, 0, 111, 1)], [box(112, 0, 113, 1)],
    ]}
    with database.engine.connect() as conn:
        result = measure(conn, "fire_events", area, "POINT(112 0)", "POINT(111.5 0.5)",
                         "POINT(110.5 0.5)", limit=1)
    assert result.count == 2 and result.feature_ids == [1] and result.next_offset == 1


@pytest.fixture
def snapshot():
    with database.engine.connect() as conn:
        if not conn.scalar(text("SELECT to_regclass('catalog.imports')")):
            pytest.skip("Data migrations have not been applied")
        if not SOURCES.keys() <= analysis.imported_layers(conn):
            pytest.skip("Snapshot has not been fully imported")


async def test_snapshot_intersection_and_feature_ids(client, snapshot):
    layers = (await client.get("/api/v1/layers")).json()
    assert {l["layer"] for l in layers if l["available"]} == set(SOURCES)
    payload = {"geometry": SAMPLE, "layers": list(SOURCES), "limit": 2}
    response = await client.post(URL, json=payload)
    assert response.status_code == 200
    results = response.json()["results"]
    assert set(results) == set(SOURCES)
    for layer, summary in results.items():
        for feature_id in summary["feature_ids"]:
            details = await client.get(f"/api/v1/features/{layer}/{feature_id}")
            assert details.status_code == 200 and details.json()["id"] == feature_id
            assert "geom" not in details.json()["properties"]
    assert results["provinces"]["feature_ids"] == ["ID-KS"]
    assert results["buildings"]["affected_area_m2"] > 0
    assert results["roads"]["affected_length_m"] > 0
    assert results["buildings"]["next_offset"] == 2
    second = await client.post(URL, json={**payload, "layers": ["buildings"], "offset": 2})
    page = second.json()["results"]["buildings"]
    assert set(page["feature_ids"]).isdisjoint(results["buildings"]["feature_ids"])
    assert page["affected_area_m2"] == pytest.approx(results["buildings"]["affected_area_m2"])
    assert page["count"] == results["buildings"]["count"]


async def test_outside_area_and_unknown_id(client, snapshot):
    r = await client.post(URL, json={"geometry": polygon(box(10, 0, 11, 1)), "include_feature_ids": False})
    assert r.json()["results"] == {
        "roads": {"count": 0, "affected_length_m": 0},
        "buildings": {"count": 0, "affected_area_m2": 0, "affected_area_ha": 0},
    }
    assert (await client.get("/api/v1/features/roads/9223372036854775807")).status_code == 404
    assert (await client.get("/api/v1/features/roads/xyz")).status_code == 422
