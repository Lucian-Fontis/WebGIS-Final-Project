SET ROLE webgis_app;
DO $check$
DECLARE
    item text;
    actual bigint;
    expected bigint;
BEGIN
    PERFORM PostGIS_Version();
    FOREACH item IN ARRAY ARRAY['provinces','admin_boundaries','buildings','roads','landuse','pois','fire_events']
    LOOP
        SELECT kept_count INTO expected FROM catalog.imports WHERE layer = item;
        EXECUTE format('SELECT count(*) FROM spatial.%I', item) INTO actual;
        IF expected IS NULL OR actual = 0 OR actual <> expected THEN
            RAISE EXCEPTION 'Missing or incomplete layer %', item;
        END IF;
        IF NOT EXISTS (SELECT FROM pg_indexes WHERE schemaname='spatial' AND tablename=item
                        AND indexdef LIKE '%USING gist (geom)%') THEN
            RAISE EXCEPTION 'Missing spatial index on %', item;
        END IF;
    END LOOP;
    IF (SELECT count(*) FROM economic.building_costs WHERE price_year=2025) < 4
       OR (SELECT count(*) FROM economic.road_costs WHERE price_year=2025) < 4
       OR (SELECT count(*) FROM economic.landuse_costs WHERE price_year=2025) < 6
       OR (SELECT count(*) FROM economic.damage_scenarios) < 4
       OR (SELECT count(*) FROM catalog.raster_classes WHERE raster_id='hybrid_2020') <> 14 THEN
        RAISE EXCEPTION 'Missing prices, scenarios or raster legend';
    END IF;
    PERFORM 1 FROM spatial.poi_features LIMIT 1;
    PERFORM 1 FROM spatial.landuse_features LIMIT 1;
    PERFORM 1 FROM spatial.study_area LIMIT 1;
END
$check$;
RESET ROLE;
