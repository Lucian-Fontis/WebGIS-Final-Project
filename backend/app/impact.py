"""Conditional full-loss estimates for a user-defined burn footprint."""
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from .analysis import IntersectionRequest, LayerResult, measure_layer, validated_area
from .layers import SOURCES, imported_layers, map_connection

router = APIRouter(prefix="/api/v1", tags=["Economic loss"])
YEAR = 2025
RASTER = "hybrid_2020"
# Proxy for ordinary motor roads. OSM fclass alone does not establish pavement.
ROAD_CLASSES = [
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "residential",
    "service", "unclassified", "living_street", "busway",
]


class ImpactRequest(IntersectionRequest):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "geometry": {"type": "Polygon", "coordinates": [[
            [114.584, -3.33], [114.586, -3.33], [114.586, -3.328],
            [114.584, -3.328], [114.584, -3.33],
        ]]},
        "layers": ["buildings", "roads", "landuse", "pois"],
        "include_feature_ids": True, "limit": 5,
    }]})
    damage_level: Literal["complete"] = "complete"


class Rates(BaseModel):
    currency: Literal["IDR"] = "IDR"
    price_year: int = YEAR
    damage_level: Literal["complete"] = "complete"
    building_idr_per_m2: int
    assumed_floors: int
    road_width_m: float
    road_idr_per_m: int
    road_classes: list[str] = ROAD_CLASSES
    exclude_bridges_and_tunnels: bool = True
    land_idr_per_ha: dict[str, int]


class AssetLoss(LayerResult):
    loss: int


class LandClass(BaseModel):
    code: int
    label: str
    area_ha: float
    category: str | None = None
    loss: int | None = None


class LandLoss(BaseModel):
    source: str = RASTER
    priced_area_ha: float
    unpriced_area_ha: float
    nodata_area_ha: float
    classes: list[LandClass]
    loss: int


class ImpactResults(BaseModel):
    buildings: AssetLoss | None = None
    roads: AssetLoss | None = None
    landuse: LandLoss | None = None
    pois: LayerResult | None = None
    fire_events: LayerResult | None = None
    provinces: LayerResult | None = None


class ImpactResponse(BaseModel):
    scenario: Literal["assumed_full_burn"] = "assumed_full_burn"
    label: str = "圈選範圍全燒情境下，已計價資產的潛在損失"
    currency: Literal["IDR"] = "IDR"
    price_year: int = YEAR
    rates: Rates
    results: ImpactResults
    total_loss: int
    warnings: list[str]


def load_rates(conn) -> Rates:
    row = conn.execute(text("""
        SELECT b.idr_per_m2, b.assumed_floors, r.width_m, r.idr_per_m
        FROM economic.building_costs b JOIN economic.road_costs r USING(price_year,scenario)
        WHERE price_year=:year AND scenario='complete'
    """), {"year": YEAR}).one_or_none()
    if not row:
        raise HTTPException(503, "缺少全毀情境的重建單價。")
    land = conn.execute(text("""
        SELECT category, idr_per_ha FROM economic.landuse_costs WHERE price_year=:year
    """), {"year": YEAR})
    return Rates(building_idr_per_m2=row.idr_per_m2, assumed_floors=row.assumed_floors,
                 road_width_m=row.width_m, road_idr_per_m=row.idr_per_m,
                 land_idr_per_ha=dict(land.all()))


def idr(quantity: float, rate: int) -> int:
    return int((Decimal(str(quantity)) * rate).to_integral_value(rounding=ROUND_HALF_UP))


def land_loss(areas: dict[int, float], legend: dict, rates: Rates) -> LandLoss:
    classes = []
    priced = unpriced = 0.0
    total = 0
    for code, area in sorted(areas.items()):
        if code == 0:
            continue
        label, category = legend[code]
        loss = None
        if category is not None:
            if category not in rates.land_idr_per_ha:
                raise HTTPException(503, "缺少土地分類單價。")
            loss = idr(area, rates.land_idr_per_ha[category])
            total += loss
            priced += area
        else:
            unpriced += area
        classes.append(LandClass(code=code, label=label, area_ha=area,
                                 category=category, loss=loss))
    return LandLoss(priced_area_ha=priced, unpriced_area_ha=unpriced,
                    nodata_area_ha=areas.get(0, 0), classes=classes, loss=total)


def raster_inputs(conn, area):
    rows = conn.execute(text("""
        SELECT value, label, cost_category, cost_year
        FROM catalog.raster_classes WHERE raster_id=:raster
    """), {"raster": RASTER}).all()
    legend = {r.value: (r.label, r.cost_category) for r in rows}
    if (set(legend) != set(range(1, 15))
            or any(r.cost_year != YEAR for r in rows if r.cost_category)):
        raise HTTPException(503, "土地覆蓋圖或分類價格對照尚未就緒。")
    # Limit projection and pixel reads to the study area, including for large AOIs.
    geometry = conn.scalar(text("""
        SELECT CAST(ST_AsGeoJSON(ST_Transform(ST_CollectionExtract(
            ST_Intersection(geom, ST_GeomFromEWKB(:area)), 3), 3857)) AS json)
        FROM spatial.study_area
    """), {"area": area})
    return geometry, legend


@router.get("/costs", summary="查詢全燒情境採用的 2025 年印尼盾單價與道路篩選規則")
def costs() -> Rates:
    with map_connection() as conn:
        return load_rates(conn)


@router.post("/analysis/impact", response_model_exclude_none=True,
             summary="估算圈選範圍全燒時已計價資產的潛在損失",
             responses={503: {"description": "所需資料或單價未就緒"},
                        504: {"description": "查詢逾時"}})
def impact(request: ImpactRequest) -> ImpactResponse:
    """圈內建築占地、合資格道路及指定農地按全損計價。landuse 採 2020 土地覆蓋網格。
    設施、火點和省界只作統計。結果不代表實際災損或火勢預測。
    """
    warnings = ["假設研究區內的圈選範圍全部燃燒，沒有推算實際火場或發生機率。"]
    if not {"buildings", "roads", "landuse"}.intersection(request.layers):
        raise HTTPException(422, "請至少選取一個可估價圖層（buildings、roads、landuse）。")
    results = ImpactResults()
    with map_connection() as conn:
        area = validated_area(conn, request.geometry)
        required = set(request.layers) - {"landuse"}
        if "landuse" in request.layers:
            required.add("provinces")
        missing = required - imported_layers(conn)
        if missing:
            raise HTTPException(503, "圖層尚未匯入：" + ", ".join(sorted(missing)))
        rates = load_rates(conn)
        if "landuse" in request.layers:
            geometry, legend = raster_inputs(conn, area)
        for layer in request.layers:
            if layer == "landuse":
                continue
            measurement = measure_layer(
                conn, SOURCES[layer], area, request,
                road_classes=rates.road_classes if layer == "roads" else None,
            )
            if layer == "buildings":
                loss = idr(measurement.affected_area_m2, rates.assumed_floors * rates.building_idr_per_m2)
                results.buildings = AssetLoss(**measurement.model_dump(), loss=loss)
            elif layer == "roads":
                loss = idr(measurement.affected_length_m, rates.road_idr_per_m)
                results.roads = AssetLoss(**measurement.model_dump(), loss=loss)
                if measurement.excluded_count:
                    warnings.append("橋隧、步道與其他不適用車行道路單價的路段已排除。")
            else:
                setattr(results, layer, measurement)
    # Release the DB connection before reading the local COG.
    if "landuse" in request.layers:
        try:
            from .landcover import read_landcover
        except ImportError as exc:
            raise HTTPException(503, "土地覆蓋分析套件尚未安裝，請重建 API 容器。") from exc
        areas = read_landcover(geometry)
        results.landuse = land_loss(areas, legend, rates)
        if not areas:
            warnings.append("範圍內沒有土地覆蓋像元中心，無法據此判定土地無損失。")
        if results.landuse.unpriced_area_ha or results.landuse.nodata_area_ha:
            warnings.append("土地項目只估算農作物與油棕。未計價或無資料的面積不代表零損失。")
    total = sum(r.loss for r in (results.buildings, results.roads, results.landuse) if r)
    return ImpactResponse(results=results, rates=rates, total_loss=total, warnings=warnings)
