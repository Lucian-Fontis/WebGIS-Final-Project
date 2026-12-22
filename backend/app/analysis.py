"""Intersect WGS84 areas with full-resolution, province-clipped vector data."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .layers import SOURCES, Layer, Source, imported_layers, map_connection

router = APIRouter(prefix="/api/v1/analysis", tags=["Analysis"])
Position = tuple[
    Annotated[float, Field(strict=True, ge=-180, le=180)],
    Annotated[float, Field(strict=True, ge=-90, le=90)],
]
Ring = Annotated[list[Position], Field(min_length=4)]
Rings = Annotated[list[Ring], Field(min_length=1)]


class Polygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: Rings


class MultiPolygon(BaseModel):
    type: Literal["MultiPolygon"]
    coordinates: list[Rings] = Field(min_length=1)


class IntersectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "geometry": {"type": "Polygon", "coordinates": [[
            [114.584, -3.33], [114.586, -3.33], [114.586, -3.328],
            [114.584, -3.328], [114.584, -3.33],
        ]]},
        "layers": ["buildings", "roads"], "include_feature_ids": True,
        "limit": 100, "offset": 0,
    }]})
    geometry: Polygon | MultiPolygon = Field(discriminator="type")
    layers: list[Layer] = Field(default_factory=lambda: ["buildings", "roads"],
                                min_length=1, max_length=len(SOURCES))
    include_feature_ids: bool = Field(True, strict=True)
    limit: int = Field(1000, ge=1, le=5000, strict=True, description="每個圖層的 ID 頁面大小")
    offset: int = Field(0, ge=0, le=2**63-1, strict=True, description="每個圖層略過的 ID 筆數")

    @field_validator("geometry")
    @classmethod
    def check_rings(cls, shape):
        polygons = [shape.coordinates] if isinstance(shape, Polygon) else shape.coordinates
        vertices = 0
        for polygon in polygons:
            for ring in polygon:
                if ring[0] != ring[-1]:
                    raise ValueError("多邊形的每個環都必須閉合。")
                vertices += len(ring)
        if vertices > 10000:
            raise ValueError("單次分析最多 10,000 個座標點，請簡化圖形。")
        return shape

    @field_validator("layers")
    @classmethod
    def unique_layers(cls, layers):
        if len(layers) != len(set(layers)):
            raise ValueError("圖層名稱不可重複。")
        return layers


class LayerResult(BaseModel):
    count: int
    feature_ids: list[int | str] | None = None
    next_offset: int | None = None
    affected_area_m2: float | None = None
    affected_area_ha: float | None = None
    affected_length_m: float | None = None
    excluded_length_m: float | None = None
    excluded_count: int | None = None


class IntersectionResponse(BaseModel):
    results: dict[Layer, LayerResult]


def validated_area(conn: Connection, geometry: Polygon | MultiPolygon) -> bytes:
    row = conn.execute(text("""
        WITH input AS (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:geojson),4326) AS geom)
        SELECT ST_IsValid(geom, 0) AND NOT ST_IsEmpty(geom) AS valid,
               ST_AsEWKB(geom) AS ewkb FROM input
    """), {"geojson": geometry.model_dump_json()}).one()
    if not row.valid:
        raise HTTPException(422, "多邊形無效，請檢查自交、重疊或孔洞位置。")
    return row.ewkb


def measure_layer(conn: Connection, source: Source, area: bytes,
                  request: IntersectionRequest, *, road_classes: list[str] | None = None) -> LayerResult:
    if source.geometry == "Point":
        # ST_Intersects includes points on the AOI boundary.
        measure = "1"
    else:
        function, dimension = ("ST_Length", 2) if source.geometry == "MultiLineString" else ("ST_Area", 3)
        # Clip first. Discard intersections of lower dimension (e.g. a corner touch).
        measure = f"""{function}(CAST(
            CASE WHEN ST_Covers(aoi,geom) THEN geom
                 ELSE ST_CollectionExtract(ST_Intersection(geom,aoi),{dimension})
            END AS geography))"""

    eligibility = "TRUE"
    excluded = ""
    if road_classes is not None:
        eligibility = """COALESCE(fclass = ANY(CAST(:classes AS text[]))
                                 AND bridge = 'F' AND tunnel = 'F', FALSE)"""
        excluded = """, (SELECT count(*) FROM measured WHERE amount > 0 AND NOT eligible) AS skipped,
                        (SELECT COALESCE(sum(amount), 0) FROM measured
                         WHERE amount > 0 AND NOT eligible) AS skipped_m"""
    ids = ""
    if request.include_feature_ids:
        ids = """, ARRAY(SELECT id FROM hits ORDER BY id LIMIT :limit OFFSET :offset) AS ids"""
    # Materialize the scalar measurement once per candidate. Page only the IDs,
    # never the aggregation. All source table names are fixed in SOURCES.
    query = text(f"""
        WITH measured AS MATERIALIZED (
            SELECT id, {measure} AS amount, {eligibility} AS eligible
            FROM {source.table}
            CROSS JOIN (SELECT ST_GeomFromEWKB(:area) AS aoi) input
            WHERE ST_Intersects(geom,aoi)
        ), hits AS (
            SELECT id, amount FROM measured WHERE amount > 0 AND eligible
        )
        SELECT count(*) AS n, COALESCE(sum(amount),0) AS total {ids} {excluded}
        FROM hits
    """)
    row = conn.execute(query, {"area": area, "limit": request.limit, "offset": request.offset,
                               "classes": road_classes}).one()
    result = LayerResult(count=row.n)
    if request.include_feature_ids:
        result.feature_ids = row.ids
        following = request.offset + len(row.ids)
        if following < row.n:
            result.next_offset = following
    if source.geometry == "MultiPolygon":
        result.affected_area_m2 = row.total
        result.affected_area_ha = row.total / 10000
    elif source.geometry == "MultiLineString":
        result.affected_length_m = row.total
        if road_classes is not None:
            result.excluded_count = row.skipped
            result.excluded_length_m = row.skipped_m
    return result


@router.post(
    "/intersect", summary="依自訂範圍統計相交物件、面積與長度",
    response_model_exclude_none=True,
    responses={503: {"description": "圖層未就緒"}, 504: {"description": "查詢逾時"}},
)
def intersect(request: IntersectionRequest) -> IntersectionResponse:
    """傳入 WGS84 GeoJSON 幾何（經度、緯度）。面積及長度為各物件相交部分加總。"""
    with map_connection() as conn:
        area = validated_area(conn, request.geometry)
        missing = set(request.layers) - imported_layers(conn)
        if missing:
            raise HTTPException(503, "圖層尚未匯入：" + ", ".join(sorted(missing)))
        return IntersectionResponse(results={
            layer: measure_layer(conn, SOURCES[layer], area, request)
            for layer in request.layers
        })
