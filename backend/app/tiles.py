"""Render lightweight, display-only vector tiles from the imported snapshot."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import engine

router = APIRouter(prefix="/api/v1/tiles", tags=["Map"])
Layer = Literal["provinces", "landuse", "roads", "pois", "buildings", "fire_events"]
MIN_ZOOM = {
    "provinces": 0, "landuse": 7, "roads": 10,
    "pois": 9, "buildings": 13, "fire_events": 9,
}
MVT = "application/vnd.mapbox-vector-tile"


def render_tile(layer: Layer, z: int, x: int, y: int) -> bytes:
    # Only allow fixed local table names. Use the spatial index before transforming.
    if layer not in MIN_ZOOM:
        raise ValueError(layer)
    table = {"pois": "poi_features", "landuse": "landuse_features"}.get(layer, layer)
    # The native MVT ID field is numeric. Province ISO codes stay as text properties.
    id_arg = "" if layer == "provinces" else ", 'id'"
    query = text(f"""
        WITH bounds AS (
            SELECT ST_TileEnvelope(:z,:x,:y) AS tile,
                   ST_Transform(ST_TileEnvelope(:z,:x,:y,margin => 64.0/4096),4326) AS search
        ), features AS (
            SELECT id, ST_AsMVTGeom(ST_Transform(geom,3857), tile,4096,64,true) AS geom
            FROM spatial.{table} CROSS JOIN bounds
            WHERE geom && search
        )
        SELECT ST_AsMVT(features, :layer, 4096, 'geom'{id_arg})
        FROM features WHERE geom IS NOT NULL
    """)
    with engine.connect() as conn:
        return bytes(conn.execute(query, {"layer": layer, "z": z, "x": x, "y": y}).scalar_one())


@router.get(
    "/{layer}/{z}/{x}/{y}.pbf",
    summary="取得 XYZ 向量圖磚（顯示用）",
    response_class=Response,
    responses={
        200: {"content": {MVT: {"schema": {"type": "string", "format": "binary"}}}},
        204: {"description": "無物件或尚未達到該圖層的顯示層級"},
        503: {"description": "空間資料尚未就緒或暫時無法查詢"},
    },
)
def get_tile(
    layer: Layer, z: Annotated[int, Path(ge=0, le=22)],
    x: Annotated[int, Path(ge=0)], y: Annotated[int, Path(ge=0)],
):
    if x >= 2**z or y >= 2**z:
        raise HTTPException(422, "Invalid XYZ tile coordinates")
    if z < MIN_ZOOM[layer]:
        return Response(status_code=204)
    try:
        data = render_tile(layer, z, x, y)
    except SQLAlchemyError:
        raise HTTPException(503, "Map data unavailable") from None
    if not data:
        return Response(status_code=204)
    return Response(data, media_type=MVT)
