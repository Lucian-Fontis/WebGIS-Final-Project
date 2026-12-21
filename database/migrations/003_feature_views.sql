-- The source may label one geometry with several classes. Render/count it once,
-- retaining all classification rows for attribute queries and provenance.
CREATE VIEW spatial.poi_features AS
SELECT min(id) AS id, osm_id, geom, array_agg(id ORDER BY id) AS source_ids,
       array_agg(DISTINCT fclass ORDER BY fclass) AS classes
FROM spatial.pois GROUP BY osm_id,geom;

CREATE VIEW spatial.landuse_features AS
SELECT min(id) AS id, osm_id, geom, array_agg(id ORDER BY id) AS source_ids,
       array_agg(DISTINCT fclass ORDER BY fclass) AS classes
FROM spatial.landuse GROUP BY osm_id,geom;

GRANT SELECT ON spatial.poi_features, spatial.landuse_features TO webgis_app;
