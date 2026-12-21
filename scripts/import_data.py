"""Stream the local source snapshot. Each layer and its provenance commit together."""
import argparse
from contextlib import contextmanager
import csv
import hashlib
from zipfile import ZipFile

import ijson
import orjson

from migrate import ROOT, connect, migrate
from prepare_lulc import BOUNDARY, COG, RAW, SOURCE

FIRE = RAW / "fire/kalimantan_fire_2022_2026_aug_oct.geojson"
OSM = {
    "admin_boundaries": "admin", "pois": "pois", "landuse": "landuse",
    "roads": "road", "buildings": "building",
}
LAYERS = ["provinces", *OSM, "fire_events"]
PROVINCES = {"ID-KT", "ID-KS", "ID-KB", "ID-KI", "ID-KU"}


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@contextmanager
def source(layer):
    if layer in OSM:
        archives = list((RAW / "osm").glob("kalimantan_osm*.zip"))
        if len(archives) != 1:
            raise ValueError("Expected exactly one data/raw/osm/kalimantan_osm*.zip")
        archive = archives[0]
        member = f"kalimantan_osm/osm_{OSM[layer]}.geojson"
        with ZipFile(archive) as z, z.open(member) as stream:
            yield stream, str(archive.relative_to(ROOT)) + "/" + member
    else:
        path = FIRE if layer == "fire_events" else BOUNDARY
        with path.open("rb") as stream:
            yield stream, str(path.relative_to(ROOT))


def columns(layer):
    # Only these hardcoded expressions and table names are interpolated into SQL.
    if layer == "provinces":
        return "id,name,shape_id", "p->>'shapeISO',p->>'shapeName',p->>'shapeID'"
    if layer == "fire_events":
        return "id,observed_at_utc,frp_mw", "seq,(p->>'observed_at_utc')::timestamptz,(p->>'frp_mw')::float8"
    names = "id,osm_id,code,fclass,name"
    values = "(p->>'fid')::bigint,p->>'osm_id',(p->>'code')::int,p->>'fclass',NULLIF(p->>'name','')"
    if layer == "buildings":
        names += ",building_type"
        values += ",NULLIF(p->>'type','')"
    if layer == "roads":
        names += ",ref,oneway,maxspeed,layer,bridge,tunnel"
        values += ",NULLIF(p->>'ref',''),p->>'oneway',(p->>'maxspeed')::int,(p->>'layer')::int,p->>'bridge',p->>'tunnel'"
    return names, values


def stage(db, stream, layer):
    db.execute("""CREATE TEMP TABLE batch(
        seq bigint, p jsonb, g text NOT NULL
    ) ON COMMIT DROP""")
    count = 0
    with db.cursor().copy("COPY batch FROM STDIN") as copy:
        for count, feature in enumerate(ijson.items(stream, "features.item", use_float=True), 1):
            copy.write_row((count, orjson.dumps(feature["properties"]).decode(),
                            orjson.dumps(feature["geometry"]).decode()))
            if count % 500000 == 0:
                print(layer, "read", count)
    if not count:
        raise ValueError(f"Empty source: {layer}")
    return count


def ingest(db, layer, mask_hash):
    if layer not in LAYERS:
        raise ValueError(layer)
    with source(layer) as (stream, path):
        file_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        digest = hashlib.sha256((file_hash + mask_hash).encode()).hexdigest()
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(671903)")
        previous = db.execute("SELECT digest,kept_count FROM catalog.imports WHERE layer=%s",
                              (layer,)).fetchone()
        if previous:
            if previous[0] != digest:
                raise ValueError(f"{layer} source changed. Review before replacing this snapshot.")
            print(layer, "unchanged", previous[1])
            return
        print(layer, "reading", path)
        with source(layer) as (stream, _):
            count = stage(db, stream, layer)
        print(layer, "staged", count)
        db.execute("""CREATE TEMP TABLE parsed ON COMMIT DROP AS
            SELECT seq,p,ST_SetSRID(ST_GeomFromGeoJSON(g),4326) AS geom FROM batch""")
        db.execute("DROP TABLE pg_temp.batch")
        fixed = db.execute("""UPDATE parsed SET geom=ST_MakeValid(geom)
                              WHERE NOT ST_IsValid(geom,0)""").rowcount
        names, values = columns(layer)
        dim = 2 if layer == "roads" else 3
        # A scalar subquery keeps the dissolved mask constant for prepared GEOS predicates.
        mask = "(SELECT geom FROM spatial.study_area)"
        if layer == "provinces":
            expression = "ST_Multi(ST_CollectionExtract(geom,3))"
        elif layer == "fire_events":
            expression = f"CASE WHEN ST_Covers({mask},geom) THEN geom END"
        else:
            expression = f"""ST_Multi(ST_CollectionExtract(CASE
                WHEN ST_Covers({mask},geom) THEN geom
                WHEN ST_Intersects({mask},geom) THEN ST_Intersection({mask},geom)
                END,{dim}))"""
        kept = db.execute(f"""WITH clipped AS MATERIALIZED (
                SELECT seq,p,{expression} AS part FROM parsed
            )
            INSERT INTO spatial.{layer} ({names},geom)
            SELECT {values},part FROM clipped
            WHERE part IS NOT NULL AND NOT ST_IsEmpty(part)""").rowcount
        if layer == "provinces":
            if {r[0] for r in db.execute("SELECT id FROM spatial.provinces")} != PROVINCES:
                raise ValueError("Expected five Kalimantan provinces")
        if db.execute(f"""SELECT id FROM spatial.{layer}
                WHERE NOT ST_IsValid(geom,0) OR ST_IsEmpty(geom) LIMIT 1""").fetchone():
            raise ValueError(f"Invalid output geometry in {layer}")
        db.execute(f"CREATE INDEX {layer}_geom_idx ON spatial.{layer} USING gist(geom)")
        db.execute(f"ANALYZE spatial.{layer}")
        db.execute("""INSERT INTO catalog.imports
            (layer,source_path,digest,source_count,kept_count,repaired_count)
            VALUES (%s,%s,%s,%s,%s,%s)""", (layer,path,digest,count,kept,fixed))
    print(layer, "committed", kept, "of", count, "repaired", fixed)


def register_lulc(db):
    with ZipFile(SOURCE) as z:
        rows = list(csv.reader(z.read("colormap.txt").decode("utf-8-sig").splitlines()))
    labels = {row[0]: row[-1] for row in rows}
    expected = {"5": "Crops", "11": "Industrial palm oil", "12": "Smallholder palm oil"}
    if len(rows) != 14 or not expected.items() <= labels.items():
        raise ValueError("Unexpected land cover legend. Review the cost mapping.")
    key = "hybrid_2020"
    digest = sha256(COG)
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(671903)")
        row = db.execute("SELECT sha256 FROM catalog.rasters WHERE id=%s", (key,)).fetchone()
        if row and row[0] != digest:
            raise ValueError("Raster changed. Review before replacing the registered COG.")
        if not row:
            db.execute("INSERT INTO catalog.rasters VALUES (%s,%s,%s,2020,3857,10,0,%s)",
                       (key,str(SOURCE.relative_to(ROOT)),str(COG.relative_to(ROOT)),digest))
            for code, *rgba, label in rows:
                category = {"5":"cropland","11":"oil_palm","12":"oil_palm"}.get(code)
                db.execute("INSERT INTO catalog.raster_classes VALUES (%s,%s,%s,%s,%s,%s)",
                           (key,int(code),label,list(map(int,rgba)),2025 if category else None,category))
    print("Registered", key, len(rows), "classes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=LAYERS + ["lulc"])
    args = parser.parse_args()
    with connect() as db:
        migrate(db)
        db.execute("SET TIME ZONE 'UTC'")
        if args.only != "lulc":
            boundary_digest = sha256(BOUNDARY)
            for name in LAYERS:
                if args.only in (None, name) or name == "provinces":
                    ingest(db, name, boundary_digest)
        if args.only == "lulc" or (not args.only and COG.is_file()):
            register_lulc(db)
