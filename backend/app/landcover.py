"""Read pixel-centre classes from the local 2020 COG, in bounded windows."""
from pathlib import Path

import numpy as np
import rasterio
from fastapi import HTTPException
from rasterio.errors import RasterioError, WindowError
from rasterio.features import geometry_mask, geometry_window
from rasterio.warp import transform
from rasterio.windows import Window

MAX_WINDOW_PIXELS = 25_000_000


def row_hectares(affine, height: int) -> np.ndarray:
    """Web Mercator rows have varying ground area. Measure cell edges in EPSG:6933."""
    northings = affine.f + np.arange(height + 1) * affine.e
    eastings = np.full(height + 1, affine.c)
    eastings[1] += affine.a
    xs, ys = transform(3857, 6933, eastings, northings)
    return abs(xs[1] - xs[0]) * np.abs(np.diff(ys)) / 10000


def class_areas(dataset, geometry: dict) -> dict[int, float]:
    """The input geometry has already been clipped to the five provinces in 3857."""
    if (dataset.crs != rasterio.crs.CRS.from_epsg(3857) or dataset.nodata != 0
            or dataset.res != (10, 10) or dataset.count != 1
            or dataset.transform.b or dataset.transform.d):
        raise HTTPException(503, "土地覆蓋網格規格與登錄資料不符。")
    if not geometry["coordinates"]:
        return {}
    try:
        window = geometry_window(dataset, [geometry])
    except WindowError:
        raise HTTPException(503, "研究區與土地覆蓋網格範圍不符。") from None
    if window.width * window.height > MAX_WINDOW_PIXELS:
        raise HTTPException(422, "土地覆蓋分析範圍過大，請縮小範圍或分區查詢。")

    totals = np.zeros(15)
    rows = max(1, min(1024, 1_000_000 // int(window.width)))
    for offset in range(0, int(window.height), rows):
        block = Window(window.col_off, window.row_off + offset, window.width,
                       min(rows, window.height - offset))
        affine = dataset.window_transform(block)
        shape = (int(block.height), int(block.width))
        inside = geometry_mask([geometry], shape, affine, invert=True, all_touched=False)
        if not inside.any():
            continue
        codes = dataset.read(1, window=block)[inside]
        if codes.min() < 0 or codes.max() >= len(totals):
            raise HTTPException(503, "土地覆蓋網格含未登錄的分類。")
        weights = np.broadcast_to(row_hectares(affine, shape[0])[:, None], shape)
        totals += np.bincount(codes, weights=weights[inside], minlength=len(totals))
    return {i: float(value) for i, value in enumerate(totals) if value > 0}


def read_landcover(geometry: dict) -> dict[int, float]:
    # Never accept a GDAL path or URL from the client.
    path = Path("data/processed/lulc/kalimantan_2020.tif")
    try:
        with rasterio.open(path) as dataset:
            return class_areas(dataset, geometry)
    except (OSError, RasterioError) as exc:
        raise HTTPException(503, "土地覆蓋圖無法讀取，請檢查已處理的網格檔及掛載。") from exc
