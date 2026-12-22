from decimal import Decimal, ROUND_HALF_UP

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app import database, impact
from app.impact import Rates, idr, land_loss

URL = "/api/v1/analysis/impact"
SAMPLE = {"type": "Polygon", "coordinates": [[
    [114.584, -3.33], [114.586, -3.33], [114.586, -3.328],
    [114.584, -3.328], [114.584, -3.33],
]]}
pytestmark = pytest.mark.anyio


@pytest.fixture
def prices():
    return Rates(building_idr_per_m2=8458200, assumed_floors=1, road_width_m=5.5,
                 road_idr_per_m=5732595, land_idr_per_ha={"cropland":18509985, "oil_palm":198864835})


@pytest.fixture
def snapshot():
    with database.engine.connect() as conn:
        if not conn.scalar(text("SELECT to_regclass('catalog.imports')")):
            pytest.skip("Run data migrations first")
        if not impact.SOURCES.keys() <= impact.imported_layers(conn):
            pytest.skip("Import vector layers first")


def test_crop_palm_and_no_double_pricing(prices):
    legend = {2: ("Trees", None), 5: ("Crops", "cropland"), 11: ("Industrial", "oil_palm"),
              12: ("Smallholder", "oil_palm"), 13: ("Roads", None), 14: ("Buildings", None)}
    result = land_loss({0: 2, 2: 5, 5: 1, 11: 1, 12: 2, 13: 1, 14: 2}, legend, prices)
    assert result.loss == 18509985 + 3 * 198864835
    assert (result.priced_area_ha, result.unpriced_area_ha, result.nodata_area_ha) == (4, 8, 2)
    assert result.classes[0].loss is None
    assert idr(0.5, 1) == 1


def test_raster_area_hole_nodata_and_limits(monkeypatch):
    import numpy as np
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    from app import landcover

    with MemoryFile() as file, file.open(
        driver="GTiff", crs="EPSG:3857", width=3, height=3, count=1,
        dtype="uint8", nodata=0, transform=from_origin(0, 30, 10, 10),
    ) as ds:
        ds.write(np.array([[5,5,5],[0,11,12],[1,2,3]], dtype="uint8"), 1)
        area = {"type":"Polygon","coordinates":[
            [[0,0],[30,0],[30,30],[0,30],[0,0]],
            [[10,10],[10,20],[20,20],[20,10],[10,10]],
        ]}
        values = landcover.class_areas(ds, area)
        assert 11 not in values
        assert values[0] == pytest.approx(0.009933, abs=0.000001)
        assert values[5] == pytest.approx(3 * values[0])
        assert sum(values.values()) == pytest.approx(8 * values[0])
        monkeypatch.setattr(landcover, "MAX_WINDOW_PIXELS", 8)
        with pytest.raises(HTTPException) as exc:
            landcover.class_areas(ds, area)
        assert exc.value.status_code == 422


@pytest.mark.parametrize("fields", [
    {"damage_level": "light"}, {"damage_ratio": 0.45}, {"building_threshold": 0.5},
    {"layers": ["pois", "fire_events"]}, {"layers": ["roads", "roads"]},
    {"geometry": {"type":"Polygon","coordinates":[[[0,0],[1,1],[0,1],[1,0],[0,0]]]}},
])
async def test_scenario_and_input_validation(client, fields):
    response = await client.post(URL, json={"geometry":SAMPLE, **fields})
    assert response.status_code == 422


async def test_partial_building_and_road_selection(client, monkeypatch, prices):
    # Synthetic PostGIS fixtures. The building extends 4x beyond the AOI width.
    from contextlib import nullcontext
    from dataclasses import replace

    with database.engine.connect() as conn:
        conn.execute(text("""CREATE TEMP TABLE test_buildings ON COMMIT DROP AS
            SELECT 1 AS id, ST_MakeEnvelope(110,0,110.004,0.001,4326) AS geom"""))
        conn.execute(text("""CREATE TEMP TABLE test_roads ON COMMIT DROP AS
            SELECT id, fclass, bridge, tunnel, ST_GeomFromText('LINESTRING(109 0,111 0)',4326) AS geom
            FROM (VALUES (1,'residential','F','F'),(2,'path','F','F'),
                         (3,'primary','T','F'),(4,'secondary','F','T')) AS f(id,fclass,bridge,tunnel)"""))
        monkeypatch.setattr(impact, "map_connection", lambda: nullcontext(conn))
        monkeypatch.setattr(impact, "load_rates", lambda conn: prices)
        monkeypatch.setattr(impact, "imported_layers", lambda conn: {"buildings", "roads"})
        for layer in ("buildings", "roads"):
            monkeypatch.setitem(impact.SOURCES, layer,
                                replace(impact.SOURCES[layer], table=f"pg_temp.test_{layer}"))
        payload = {"geometry":{"type":"Polygon","coordinates":[[
            [110,0],[110.001,0],[110.001,0.001],[110,0.001],[110,0]
        ]]}}
        response = await client.post(URL, json=payload)
    assert response.status_code == 200
    result = response.json()["results"]
    b, r = result["buildings"], result["roads"]
    assert b["affected_area_m2"] == pytest.approx(12309.07, abs=0.1)
    assert b["loss"] == round(b["affected_area_m2"] * 8458200)
    assert r["feature_ids"] == [1] and r["excluded_count"] == 3
    assert r["affected_length_m"] == pytest.approx(111.31949, abs=0.001)
    assert r["excluded_length_m"] == pytest.approx(3 * r["affected_length_m"])
    assert r["loss"] == round(r["affected_length_m"] * 5732595)


async def test_impact_snapshot_and_pagination(client, snapshot):
    rates = (await client.get("/api/v1/costs")).json()
    assert rates["road_idr_per_m"] == 5732595 and rates["building_idr_per_m2"] == 8458200
    data = {"geometry": SAMPLE, "layers":["buildings","roads","pois","fire_events"], "limit":1}
    first = await client.post(URL, json=data)
    assert first.status_code == 200
    result = first.json()
    b, r = result["results"]["buildings"], result["results"]["roads"]
    assert b["count"] > 1 and len(b["feature_ids"]) == 1
    assert "loss" not in result["results"]["pois"]
    assert "loss" not in result["results"]["fire_events"]
    assert result["total_loss"] == b["loss"] + r["loss"]
    assert b["loss"] == int((Decimal(str(b["affected_area_m2"])) * 8458200)
                             .to_integral_value(rounding=ROUND_HALF_UP))
    next_page = (await client.post(URL, json={**data, "offset":1})).json()
    assert next_page["total_loss"] == result["total_loss"]
    assert next_page["results"]["buildings"]["feature_ids"] != b["feature_ids"]
    road_only = (await client.post(URL, json={**data, "layers":["roads"], "include_feature_ids":False})).json()
    assert set(road_only["results"]) == {"roads"}
    assert road_only["total_loss"] == r["loss"]
    assert "feature_ids" not in road_only["results"]["roads"]


async def test_raster_snapshot(client, snapshot):
    with database.engine.connect() as conn:
        if not conn.scalar(text("SELECT count(*) FROM catalog.rasters WHERE id='hybrid_2020'")):
            pytest.skip("Import raster first")
    response = await client.post(URL, json={"geometry":SAMPLE, "layers":["landuse"]})
    assert response.status_code == 200
    land = response.json()["results"]["landuse"]
    assert land["source"] == "hybrid_2020"
    assert 4.4 < land["priced_area_ha"] + land["unpriced_area_ha"] + land["nodata_area_ha"] < 5.4
    assert response.json()["total_loss"] == sum(c.get("loss",0) for c in land["classes"])


@pytest.mark.parametrize("x,y,code,pixels", [
    (114.6, -3.25, 5, 318),
    (110.0, -0.8, 11, 448),
    (110.4, -1.7, 12, 194),
])
async def test_observed_land_classes(client, snapshot, x, y, code, pixels):
    """Centre-pixel counts independently checked against the local QGIS raster."""
    with database.engine.connect() as conn:
        if not conn.scalar(text("SELECT count(*) FROM catalog.rasters WHERE id='hybrid_2020'")):
            pytest.skip("Import raster first")
    shape = {"type": "Polygon", "coordinates": [[
        [x-.001, y-.001], [x+.001, y-.001], [x+.001, y+.001],
        [x-.001, y+.001], [x-.001, y-.001],
    ]]}
    response = await client.post(URL, json={"geometry": shape, "layers": ["landuse"]})
    assert response.status_code == 200
    result = response.json()
    land = result["results"]["landuse"]
    selected, = [item for item in land["classes"] if "loss" in item]
    assert selected["code"] == code
    assert land["priced_area_ha"] == selected["area_ha"]
    # Analytic area correction for a Web Mercator pixel on the WGS84 ellipsoid.
    from math import cos, radians, sin
    lat = radians(y)
    e2 = 0.00669437999014
    cell_ha = 0.01 * cos(lat)**2 * (1-e2) / (1-e2*sin(lat)**2)**2
    assert selected["area_ha"] == pytest.approx(pixels * cell_ha, rel=0.00001)
    rate = 18509985 if code == 5 else 198864835
    assert result["total_loss"] == selected["loss"] == round(selected["area_ha"] * rate)


async def test_missing_raster_never_silently_returns_zero(client, monkeypatch, snapshot):
    from app import landcover

    def missing(*args, **kwargs):
        raise FileNotFoundError("private path")

    monkeypatch.setattr(landcover.rasterio, "open", missing)
    response = await client.post(URL, json={"geometry": SAMPLE, "layers": ["landuse"]})
    assert response.status_code == 503
    assert "private path" not in response.text
    assert "total_loss" not in response.json()
    response = await client.post(URL, json={"geometry": SAMPLE, "layers": ["buildings"]})
    assert response.status_code == 200
    assert response.json()["total_loss"] > 0
