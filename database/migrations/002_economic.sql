-- Proposal pp. 10–12. Scenario rates already include damage severity.
CREATE TABLE economic.damage_scenarios (
    scenario text PRIMARY KEY, building_ratio numeric(4,3) NOT NULL
        CHECK (building_ratio BETWEEN 0 AND 1)
);
INSERT INTO economic.damage_scenarios VALUES
    ('light',.30), ('moderate',.45), ('heavy',.65), ('complete',1);

CREATE TABLE economic.building_costs (
    price_year integer, scenario text REFERENCES economic.damage_scenarios,
    idr_per_m2 numeric(16,2) NOT NULL CHECK (idr_per_m2 > 0),
    assumed_floors integer NOT NULL DEFAULT 1 CHECK (assumed_floors > 0),
    PRIMARY KEY (price_year, scenario)
);
INSERT INTO economic.building_costs(price_year,scenario,idr_per_m2) VALUES
    (2025,'light',2537460),(2025,'moderate',3806190),
    (2025,'heavy',5497830),(2025,'complete',8458200);

CREATE TABLE economic.road_costs (
    price_year integer, scenario text REFERENCES economic.damage_scenarios,
    idr_per_m2 numeric(16,2) NOT NULL CHECK (idr_per_m2 > 0),
    width_m numeric(6,2) NOT NULL DEFAULT 5.5 CHECK (width_m > 0),
    idr_per_m numeric(18,2) GENERATED ALWAYS AS (idr_per_m2 * width_m) STORED,
    PRIMARY KEY (price_year, scenario)
);
INSERT INTO economic.road_costs(price_year,scenario,idr_per_m2) VALUES
    (2025,'light',345210),(2025,'moderate',411810),
    (2025,'heavy',844710),(2025,'complete',1042290);

CREATE TABLE economic.landuse_costs (
    price_year integer, category text, idr_per_ha numeric(18,2) NOT NULL CHECK (idr_per_ha > 0),
    PRIMARY KEY (price_year, category)
);
INSERT INTO economic.landuse_costs VALUES
    (2025,'oil_palm',198864835),(2025,'logging_concession',172633030),
    (2025,'natural_forest',91296529),(2025,'rubber',37199027),
    (2025,'wood_fibre',26992796),(2025,'cropland',18509985);

-- NULL means unpriced, not zero loss. No duplicate valuation of roads or buildings.
CREATE TABLE catalog.raster_classes (
    raster_id text REFERENCES catalog.rasters, value integer, label text NOT NULL,
    rgba smallint[] NOT NULL, cost_year integer, cost_category text,
    PRIMARY KEY (raster_id, value),
    FOREIGN KEY (cost_year,cost_category) REFERENCES economic.landuse_costs MATCH FULL
);
GRANT SELECT ON ALL TABLES IN SCHEMA economic TO webgis_app;
GRANT SELECT ON catalog.raster_classes TO webgis_app;
