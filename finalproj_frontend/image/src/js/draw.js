let drawSource;
let drawLayer
let mouseInteraction = undefined;
let selectInteraction = undefined;
let snapInteraction = undefined;

$(function () {
    drawSource = new ol.source.Vector();
    drawLayer = new ol.layer.Vector({
        source: drawSource,
        style: new ol.style.Style({
            stroke: new ol.style.Stroke({
                color: 'rgb(191, 0, 0)',
                width: 3,
            }),
            fill: new ol.style.Fill({
                color: 'rgba(251, 76, 76, 0.43)'
            })
        })
    });
    map.addLayer(drawLayer);
});

function clearAll() {
    if (mouseInteraction !== undefined) map.removeInteraction(mouseInteraction);
    if (snapInteraction !== undefined) map.removeInteraction(snapInteraction);
    if(selectInteraction != undefined) map.removeInteraction(selectInteraction);
    mouseInteraction = undefined;
    snapInteraction = undefined;
    selectInteraction = undefined;
}

function drawFeature() {
    clearAll();

    const startSource = new ol.source.Vector();   // 只放這次繪製的起點，供 Snap 吸附

    mouseInteraction = new ol.interaction.Draw({
        source: drawSource,
        type: 'LineString'
    });
    snapInteraction = new ol.interaction.Snap({
        source: startSource,
        edge: false,
        pixelTolerance: 12
    });

    mouseInteraction.on('drawstart', function (event) {
        const start = event.feature.getGeometry().getFirstCoordinate();
        startSource.addFeature(new ol.Feature(new ol.geom.Point(start)));
        setHint('雙擊滑鼠結束繪製創建線段圖徵；在起點雙擊創建面圖徵');
    });

    mouseInteraction.on('drawend', function (event) {
        const feature = event.feature;
        const geom = feature.getGeometry();
        const coord = geom.getCoordinates();

        if (coord.length >= 4) {
            const first = geom.getFirstCoordinate();
            const last = geom.getLastCoordinate();
            const isClosed = (first[0] === last[0] && first[1] === last[1]);

            if (isClosed) feature.setGeometry(new ol.geom.Polygon([coord]));
        }

        clearAll();
    });

    map.addInteraction(mouseInteraction);
    map.addInteraction(snapInteraction);
}

function onDeleteKey(evt) {
    if (evt.key !== 'Delete' && evt.key !== 'Backspace') return;

    const features = selectInteraction.getFeatures();
    if (features.getLength() === 0) return;      

    features.forEach(function (feature) {
        drawSource.removeFeature(feature);
    });

    clearAll();
}


function deleteFeature() {
    clearAll();

    selectInteraction = new ol.interaction.Select({
        layers: [drawLayer], 
        hitTolerance: 5,
    });
    map.addInteraction(selectInteraction);

    document.addEventListener('keydown', onDeleteKey);
}
