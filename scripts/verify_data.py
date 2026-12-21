"""Verify the imported Kalimantan snapshot as the application's read-only role."""
import argparse

from import_data import COG, LAYERS, PROVINCES, sha256
from migrate import connect


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(db, raster):
    db.execute("SET ROLE webgis_app")
    db.execute("SET TIME ZONE 'UTC'")
    stats = dict(db.execute("SELECT layer,kept_count FROM catalog.imports").fetchall())
    for layer in LAYERS:
        total, bad = db.execute(f"""
            SELECT count(*),count(*) FILTER (WHERE ST_IsEmpty(geom) OR ST_SRID(geom) <> 4326
                OR NOT ST_IsValid(geom,0)) FROM spatial.{layer}
        """).fetchone()
        require(total == stats.get(layer) and total > 0 and bad == 0, f"Bad data in {layer}")
        index = db.execute("""SELECT 1 FROM pg_indexes WHERE schemaname='spatial'
            AND tablename=%s AND indexdef LIKE '%%USING gist (geom)%%'""", (layer,)).fetchone()
        require(index, f"Missing index on {layer}")
        require(not db.execute("SELECT has_table_privilege(current_user,%s,'INSERT,UPDATE,DELETE')",
                               (f"spatial.{layer}",)).fetchone()[0], "Unexpected write access")
        print(layer, total)
    require({r[0] for r in db.execute("SELECT id FROM spatial.provinces")} == PROVINCES,
            "Unexpected provinces")
    for name, source in [("poi_features","pois"), ("landuse_features","landuse")]:
        total, rows = db.execute(f"SELECT count(*),sum(cardinality(source_ids)) FROM spatial.{name}").fetchone()
        require(rows == stats[source], f"Missing classifications in {name}")
        print(name, total)
    bad_dates = db.execute("""SELECT count(*) FROM spatial.fire_events WHERE
        extract(year FROM observed_at_utc) NOT BETWEEN 2022 AND 2026 OR
        extract(month FROM observed_at_utc) NOT BETWEEN 8 AND 10""").fetchone()[0]
    require(bad_dates == 0, "Unexpected fire date")
    costs = db.execute("""SELECT count(*),bool_and(b.idr_per_m2=8458200*d.building_ratio
        AND r.idr_per_m=r.idr_per_m2*r.width_m)
        FROM economic.damage_scenarios d JOIN economic.building_costs b USING(scenario)
        JOIN economic.road_costs r USING(scenario,price_year) WHERE price_year=2025""").fetchone()
    require(costs == (4,True), "Scenario costs do not match proposal")
    if raster:
        row = db.execute("SELECT sha256 FROM catalog.rasters WHERE id='hybrid_2020'").fetchone()
        require(row and row[0] == sha256(COG), "Raster missing or modified")
        classes = dict(db.execute("""SELECT value,cost_category FROM catalog.raster_classes
            WHERE raster_id='hybrid_2020'""").fetchall())
        require(len(classes) == 14 and {k:v for k,v in classes.items() if v} ==
                {5:"cropland",11:"oil_palm",12:"oil_palm"}, "Unexpected raster class mapping")
    print("Snapshot verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--raster", action="store_true")
    args = parser.parse_args()
    with connect() as db:
        verify(db, args.raster)
