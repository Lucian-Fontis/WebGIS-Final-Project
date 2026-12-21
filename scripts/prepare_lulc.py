"""Clip the existing categorical GeoTIFF on its native grid, then publish a COG."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"
COG = ROOT / "data/processed/lulc/kalimantan_2020.tif"
BOUNDARY = RAW / "boundaries/kalimantan_provinces.geojson"
SOURCE = RAW / "lulc/Indonesia_lulc_2020.zip"
TIFF = "Indonesian_Malaysian_Hybrid_Landcover_2020.tif"


def prepare():
    if COG.exists():
        print("Keeping existing raster", COG)
        return
    os.chdir(ROOT)
    if not shutil.which("gdalwarp"):
        qgis = next(Path("/Applications").glob("QGIS*.app/Contents"), None)
        if not qgis:
            raise SystemExit("Install GDAL 3.9+ or put QGIS GDAL tools on PATH.")
        os.environ["PATH"] = str(qgis / "MacOS") + os.pathsep + os.environ["PATH"]
        if (qgis / "Resources/qgis/proj/proj.db").exists():
            os.environ.setdefault("PROJ_DATA", str(qgis / "Resources/qgis/proj"))
        if (qgis / "Resources/qgis/gdal").is_dir():
            os.environ.setdefault("GDAL_DATA", str(qgis / "Resources/qgis/gdal"))
    COG.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=COG.parent) as tmp:
        with ZipFile(SOURCE) as archive:
            src = archive.extract(TIFF, tmp)
        dst = Path(tmp) / "clipped.tif"
        # Without -tr/-tap GDAL preserves the source grid in the same CRS.
        subprocess.run([
            "gdalwarp", "-cutline", BOUNDARY, "-crop_to_cutline",
            "-r", "near", "-srcnodata", "0", "-dstnodata", "0",
            "-wm", "256", "-of", "COG", "-co", "COMPRESS=DEFLATE",
            "-co", "RESAMPLING=NEAREST", "-co", "NUM_THREADS=2",
            src, dst,
        ], check=True)
        original, output = [json.loads(subprocess.check_output(
            ["gdalinfo", "-json", path])) for path in (src, dst)]
        a, b = original["geoTransform"], output["geoTransform"]
        if not (b[1] == a[1] == 10 and b[5] == a[5] == -10
                and all(abs((a[i]-b[i])/10 - round((a[i]-b[i])/10)) < 1e-6 for i in (0, 3))
                and output["bands"][0]["noDataValue"] == 0
                and output["metadata"]["IMAGE_STRUCTURE"]["LAYOUT"] == "COG"):
            raise ValueError(f"Check output grid {a}, {b} and format before publishing")
        dst.replace(COG)
        print(COG, output["size"], b)


if __name__ == "__main__":
    prepare()
