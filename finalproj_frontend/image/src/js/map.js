// ===== 座標系統：註冊 TWD97（EPSG:3826），公園資料用 =====
// 需要在 index.html 先載入 proj4（見說明）
proj4.defs('EPSG:3826', '+proj=tmerc +lat_0=0 +lon_0=121 +k=0.9999 +x_0=250000 +y_0=0 +ellps=GRS80 +units=m +no_defs');
ol.proj.proj4.register(proj4);

// ===== basic settings and map =====
const kalimantanExtent = [108.5, -4.5, 119.2, 4.5];

const view = new ol.View({
    center: ol.proj.fromLonLat([113.85, 0]),   // 外框中心
    zoom: 6                                    // 初始值，下面的 fit 會覆蓋
});
const base = new ol.layer.Tile({
    source: new ol.source.OSM()
});

let map = new ol.Map({
  target: 'map',
  layers: [base],
  view: view,
});

// ===== layer list =====
const layers = {
    'youbikeStop':{
        'title':'臺北市YouBike站點',
        'layer': new ol.layer.Vector({
            visible: false,
            source: new ol.source.Vector({
                format: new ol.format.GeoJSON(),
                url: './data/youbike_stop.geojson',
            })
        })
    },

    'bikepath':{
        'title':'臺北市河濱自行車道',
        'layer': new ol.layer.Vector({
            visible: false,
            source: new ol.source.Vector({
                format: new ol.format.KML({ extractStyles: false }),
                url: './data/taipei_bikepath.kml',
            })
        })
    },

    'park':{
        'title':'臺北市公園',
        'layer': new ol.layer.Vector({
            visible: false,
            source: new ol.source.Vector({
                // 資料是 TWD97 公尺座標，讀取時自動轉成地圖用的 EPSG:3857
                format: new ol.format.GeoJSON({ dataProjection: 'EPSG:3826' }),
                url: './data/taipei_park.geojson',
            })
        })
    },

    'population':{
        'title':'台灣人口10m網格',
        // 先建立沒有 source 的空圖層，TIF 下載完成後再用 setSource 補上
        'layer': new ol.layer.WebGLTile({
            visible: false
        })
    }
}

// ===== 人口網格：整個檔案下載後以 blob 讀取（伺服器不支援 Range 請求） =====
fetch('./data/taiwan_pop.tif')
    .then(res => {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.blob();
    })
    .then(blob => {
        layers['population'].layer.setSource(new ol.source.GeoTIFF({
            normalize: false,
            sources: [{ blob: blob }]
        }));
    })
    .catch(err => console.error('人口網格載入失敗：', err));


const styles = {
    'youbikeStop':[new ol.style.Style({
        image: new ol.style.Circle({
            radius: 2,
            fill: new ol.style.Fill({color: 'rgba(255, 128, 0, 1)'}),
            stroke: new ol.style.Stroke({
                color: 'rgb(7, 7, 7)', width: 0.5
            })
        })
    })],

    'bikepath':[new ol.style.Style({
        stroke: new ol.style.Stroke({
            color: 'rgb(0, 110, 130)',
            width: 3,
        })
    })],

    'park':[new ol.style.Style({
        stroke: new ol.style.Stroke({
            color: 'rgb(33, 69, 46)',
            width: 2
        }),
        fill: new ol.style.Fill({
            color: 'rgba(110, 255, 81, 0.41)'
        })
    })],

    'population':{
        color: [
            'interpolate', ['linear'], ['band', 1],
            0,   [255, 255, 204, 0],      // 0 人：完全透明
            1,   [255, 237, 160, 0.6],
            5,   [254, 178,  76, 0.75],
            20,  [240,  59,  32, 0.85],
            50,  [189,   0,  38, 0.9]     // 超過 50 會維持這個顏色
        ]
    }
}

function getStyle(name){
    return styles[name];
}


function initLayers() {
  let layerList = Object.keys(layers);
  for (let i = 0; i < layerList.length; i++) {
    let target = layers[layerList[i]];
      $('<div class="checkbox"><label><input type="checkbox" class="layercontrol" name="overlayer" value="' + layerList[i] + '">' + target.title + '</label></div>').appendTo("#layerlist");
      map.addLayer(target.layer);
      target.layer.setZIndex(1000-i);
      target.layer.setStyle(getStyle(layerList[i]));
  }
}

function stream(){

    initLayers();
    //switcher
    $("input.layercontrol").change(function() {
        if($(this).is(':checked'))
            layers[$(this).val()].layer.setVisible(true);
        else
            layers[$(this).val()].layer.setVisible(false);
    });
}
$(stream);

let popup = undefined;

function closePopup() {
    if (popup !== undefined) {
        map.removeOverlay(popup);
        popup = undefined;
    }
}


const fieldLabels = { name: '名稱', stype: '類型' };
const hiddenFields = ['id'];

function isIdle() {
    return mouseInteraction === undefined &&
           (selectInteraction === undefined || !selectInteraction.getActive());
}

function buildPopupElement(feature) {
    const props = feature.getProperties();
    delete props[feature.getGeometryName()];                 // 去掉幾何欄位
    hiddenFields.forEach(function (k) { delete props[k]; });

    const entries = Object.entries(props);
    if (entries.length === 0) return null;                   // 沒有屬性就不顯示面板

    const tbody = $('<tbody>');
    entries.forEach(function ([key, value]) {
        tbody.append($('<tr>').append(
            $('<td>').text(fieldLabels[key] ?? key),
            $('<td>').text(value ?? '')
        ));
    });

    return $('<div>').addClass('info').append(
        $('<table>').addClass('table').append(
            $('<thead>').append($('<tr>').append($('<th>').text('key'), $('<th>').text('value'))),
            tbody
        )
    )[0];
}

map.on('singleclick', function (evt) {
    if (!isIdle()) return;
    closePopup();

    const feature = map.forEachFeatureAtPixel(evt.pixel, function (f) { return f; }, {
        layerFilter: function (layer) { return layer !== drawLayer; }
    });
    if (!feature) return;

    const element = buildPopupElement(feature);
    if (!element) return;

    popup = new ol.Overlay({ element: element });
    popup.setPosition(evt.coordinate);
    map.addOverlay(popup);
});