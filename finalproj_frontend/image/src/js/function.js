// 圖形轉成 Turf 可用的 GeoJSON（Turf 吃的是經緯度 EPSG:4326）
function toGeoJSON(feature) {
    return new ol.format.GeoJSON().writeFeatureObject(feature, {
        dataProjection: 'EPSG:4326',
        featureProjection: map.getView().getProjection()   // 自動取得地圖目前的座標系
    });
}

function typeFilter(types) {
    return function (feature) {
        return types.includes(feature.getGeometry().getType());
    };
}


function measureDistance(){
     clearAll();

    selectInteraction = new ol.interaction.Select({
        hitTolerance: 5,
        toggleCondition: ol.events.condition.always,
        filter: typeFilter(['Point']),
    });

    selectInteraction.on('select', function(){
        const feats = selectInteraction.getFeatures().getArray();
        if(feats.length < 2) return;
        selectInteraction.setActive(false); 

        const distKM = turf.distance(toGeoJSON(feats[0]), toGeoJSON(feats[1]), { units: 'kilometers' });
        setHint(`直線距離：${distKM.toFixed(3)} km`);
    })
    map.addInteraction(selectInteraction);

}

function measureLength(){
    clearAll();

    selectInteraction = new ol.interaction.Select({
        hitTolerance: 5,
        filter: typeFilter(['LineString', 'MultiLineString']),
    });

    selectInteraction.on('select', function(){
        const feats = selectInteraction.getFeatures().getArray();
        if(feats.length < 1) return;
        selectInteraction.setActive(false); 

        const lengthKM = turf.length(toGeoJSON(feats[0]),{ units: 'kilometers' });
        setHint(`線段長度：${lengthKM.toFixed(3)} km`);
    })
    map.addInteraction(selectInteraction);
}

function measureArea(){
    clearAll();

    selectInteraction = new ol.interaction.Select({
        hitTolerance: 5,
        filter: typeFilter(['Polygon', 'MultiPolygon'])
    });

    selectInteraction.on('select', function(){
        const feats = selectInteraction.getFeatures().getArray();
        if(feats.length < 1) return;
        selectInteraction.setActive(false); 

        const area = turf.area(toGeoJSON(feats[0]));
        setHint(`區塊面積：${area.toFixed(3)} m^2`);
    })
    map.addInteraction(selectInteraction);
}



