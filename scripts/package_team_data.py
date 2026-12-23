"""Maintainer-only export. Teammates need Docker Compose, not Python."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RELEASES = ROOT / "data/releases"
RASTER = ROOT / "data/processed/lulc/kalimantan_2020.tif"
DB = ["docker", "compose", "exec", "-T", "db"]
TABLES = (
    "public.webgis_migrations",
    "spatial.provinces", "spatial.admin_boundaries", "spatial.buildings",
    "spatial.roads", "spatial.landuse", "spatial.pois", "spatial.fire_events",
    "spatial.study_area", "spatial.landuse_features", "spatial.poi_features",
    "catalog.imports", "catalog.rasters", "catalog.raster_classes",
    "economic.building_costs", "economic.road_costs", "economic.landuse_costs",
    "economic.damage_scenarios",
)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def package():
    raster_hash = digest(RASTER)
    registered = subprocess.check_output(DB + [
        "psql", "-XAt", "-U", "postgres", "-d", "webgis_db", "-c",
        "SELECT sha256 FROM catalog.rasters WHERE id='hybrid_2020'",
    ], cwd=ROOT, text=True).strip()
    if raster_hash != registered:
        raise ValueError("The local COG does not match catalog.rasters")

    RELEASES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RELEASES) as work:
        dump = Path(work) / "webgis_db.dump"
        with dump.open("wb") as output:
            subprocess.run(DB + [
                "pg_dump", "-U", "postgres", "-d", "webgis_db", "--format=custom",
                "--no-owner", "--no-acl", "--no-comments", "--strict-names",
                *[f"--table={name}" for name in TABLES],
            ], cwd=ROOT, stdout=output, check=True)
        db_hash = digest(dump)
        archive = Path(work) / f"WebGIS-Data-{db_hash[:12]}.zip"
        with ZipFile(archive, "w", compression=ZIP_STORED) as bundle:
            bundle.write(dump, "data/team/webgis_db.dump")
            bundle.write(RASTER, "data/processed/lulc/kalimantan_2020.tif")
        with ZipFile(archive) as bundle:
            if bundle.testzip() is not None:
                raise ValueError("ZIP validation failed")
        manifest = archive.with_suffix(".sha256")
        manifest.write_text(
            f"{db_hash}  team/webgis_db.dump\n"
            f"{raster_hash}  processed/lulc/kalimantan_2020.tif\n", encoding="ascii")
        for item in (archive, manifest):
            print(item.replace(RELEASES / item.name))


if __name__ == "__main__":
    package()
