"""Shared sources for map tiles, attributes and spatial analysis."""
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import engine

router = APIRouter(prefix="/api/v1", tags=["Map"])
Layer = Literal["provinces", "landuse", "roads", "pois", "buildings", "fire_events"]
Geometry = Literal["MultiPolygon", "MultiLineString", "Point"]


@dataclass(frozen=True)
class Source:
    table: str
    geometry: Geometry
    min_zoom: int
    attributes: str


# SQL identifiers come exclusively from this registry. The two views group
# multiple classifications of the same geometry under the same public ID.
SOURCES: dict[Layer, Source] = {
    "provinces": Source("spatial.provinces", "MultiPolygon", 0, "name, shape_id"),
    "landuse": Source("spatial.landuse_features", "MultiPolygon", 7, "osm_id, classes, source_ids"),
    "roads": Source("spatial.roads", "MultiLineString", 10,
                    "osm_id, code, fclass, name, ref, oneway, maxspeed, layer, bridge, tunnel"),
    "pois": Source("spatial.poi_features", "MultiPolygon", 9, "osm_id, classes, source_ids"),
    "buildings": Source("spatial.buildings", "MultiPolygon", 13, "osm_id, code, fclass, name, building_type"),
    "fire_events": Source("spatial.fire_events", "Point", 9, "observed_at_utc, frp_mw"),
}


@contextmanager
def map_connection():
    try:
        with engine.connect() as conn:
            yield conn
    except SQLAlchemyError as exc:
        if getattr(getattr(exc, "orig", None), "sqlstate", None) == "57014":
            raise HTTPException(504, "查詢逾時，請縮小分析範圍或減少圖層。") from None
        raise HTTPException(503, "空間資料暫時無法查詢。") from None


def imported_layers(conn) -> set[str]:
    return set(conn.scalars(text("SELECT layer FROM catalog.imports")))


class LayerInfo(BaseModel):
    layer: Layer
    geometry_type: Geometry
    min_zoom: int
    available: bool


@router.get("/layers", summary="列出六種向量圖層及匯入狀態")
def list_layers() -> list[LayerInfo]:
    with map_connection() as conn:
        available = imported_layers(conn)
    return [
        LayerInfo(layer=key, geometry_type=source.geometry, min_zoom=source.min_zoom,
                  available=key in available)
        for key, source in SOURCES.items()
    ]


class FeatureDetail(BaseModel):
    layer: Layer
    id: int | str
    properties: dict[str, Any]


@router.get("/features/{layer}/{feature_id}", summary="按圖磚或分析結果中的 ID 查詢屬性")
def get_feature(layer: Layer, feature_id: str) -> FeatureDetail:
    source = SOURCES[layer]
    if layer == "provinces":
        key = feature_id
    elif (feature_id.isascii() and feature_id.isdecimal() and len(feature_id) <= 19
          and int(feature_id) < 2**63):
        key = int(feature_id)
    else:
        raise HTTPException(422, "此圖層需要整數 ID。")

    fields = source.attributes
    if layer in ("landuse", "pois"):
        # Retain all names and codes without returning large source geometries.
        fields += f""", (SELECT json_agg(json_build_object(
            'id', r.id, 'name', r.name, 'code', r.code, 'fclass', r.fclass) ORDER BY r.id)
            FROM spatial.{layer} r WHERE r.id = ANY(f.source_ids)) AS classifications"""
    with map_connection() as conn:
        if layer not in imported_layers(conn):
            raise HTTPException(503, "圖層尚未匯入。")
        row = conn.execute(text(
            f"SELECT {fields} FROM {source.table} f WHERE f.id = :feature_id"
        ), {"feature_id": key}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "找不到指定物件。")
    return FeatureDetail(layer=layer, id=key, properties=dict(row))
