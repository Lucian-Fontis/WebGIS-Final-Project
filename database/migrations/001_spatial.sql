CREATE SCHEMA spatial;
CREATE SCHEMA catalog;
CREATE SCHEMA economic;

-- One immutable source snapshot per layer. The digest includes the province mask.
CREATE TABLE catalog.imports (
    layer text PRIMARY KEY,
    source_path text NOT NULL,
    digest text NOT NULL,
    source_count bigint NOT NULL,
    kept_count bigint NOT NULL CHECK (kept_count BETWEEN 1 AND source_count),
    repaired_count bigint NOT NULL DEFAULT 0,
    imported_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE spatial.provinces (
    id text PRIMARY KEY,
    name text NOT NULL,
    shape_id text UNIQUE NOT NULL,
    geom geometry(MultiPolygon,4326) NOT NULL
);
CREATE VIEW spatial.study_area AS
    SELECT ST_Union(geom) AS geom FROM spatial.provinces;

-- Keep original feature IDs within each source layer. osm_id is not a numeric key.
CREATE TABLE spatial.buildings (
    id bigint PRIMARY KEY, osm_id text NOT NULL, code integer, fclass text, name text,
    building_type text, geom geometry(MultiPolygon,4326) NOT NULL
);
CREATE TABLE spatial.roads (
    id bigint PRIMARY KEY, osm_id text NOT NULL, code integer, fclass text, name text,
    ref text, oneway text, maxspeed integer, layer integer, bridge text, tunnel text,
    geom geometry(MultiLineString,4326) NOT NULL
);
CREATE TABLE spatial.pois (
    id bigint PRIMARY KEY, osm_id text NOT NULL, code integer, fclass text, name text,
    geom geometry(MultiPolygon,4326) NOT NULL
);
CREATE TABLE spatial.landuse (LIKE spatial.pois INCLUDING ALL);
-- Partial OSM coverage, currently Bengkayang only. Never use as the study area.
CREATE TABLE spatial.admin_boundaries (LIKE spatial.pois INCLUDING ALL);
CREATE TABLE spatial.fire_events (
    id bigint PRIMARY KEY,
    observed_at_utc timestamptz NOT NULL,
    frp_mw double precision,
    geom geometry(Point,4326) NOT NULL
);
CREATE INDEX fire_events_time_idx ON spatial.fire_events (observed_at_utc);

CREATE TABLE catalog.rasters (
    id text PRIMARY KEY, source_path text NOT NULL, file_path text NOT NULL,
    year integer NOT NULL, srid integer NOT NULL, pixel_size_m numeric NOT NULL,
    nodata integer NOT NULL, sha256 text NOT NULL
);
GRANT USAGE ON SCHEMA spatial, catalog, economic TO webgis_app;
GRANT SELECT ON ALL TABLES IN SCHEMA spatial, catalog TO webgis_app;
