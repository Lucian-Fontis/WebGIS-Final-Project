# 自訂範圍空間分析

服務預設在 `http://127.0.0.1:8000`，可從 [Swagger UI](http://127.0.0.1:8000/docs) 直接測試。啟動、匯入和資料來源請參閱 [README](../README.md) 及 [圖資說明](data.md)。

## 用圖層名稱和 ID 串接

1. `GET /api/v1/layers` 提供每層的 `layer`、`geometry_type`、`available`、`min_zoom`。僅選取已匯入且要分析的圖層。`min_zoom` 只影響地圖顯示，與分析結果無關。
2. `POST /api/v1/analysis/intersect` 接收使用者繪製的幾何和圖層名稱，回傳各層統計與 ID。
3. 依照 `layer` 和 `feature_ids` 標示圖磚中的物件。點選物件時，呼叫 `GET /api/v1/features/{layer}/{feature_id}` 取得 `layer`、`id`、`properties`。省界使用文字代碼，其他圖層使用數字。屬性回應不含幾何。

## 直接測試

以下 JavaScript 可從本機前端執行。範例涵蓋南加里曼丹一小塊市區，刻意只回傳每層前兩個 ID。

```js
const api = "http://127.0.0.1:8000/api/v1";
const request = {
  geometry: {
    type: "Polygon",
    coordinates: [[
      [114.584, -3.330], [114.586, -3.330], [114.586, -3.328],
      [114.584, -3.328], [114.584, -3.330]
    ]]
  },
  layers: ["buildings", "roads"],
  include_feature_ids: true,
  limit: 2,
  offset: 0
};
const response = await fetch(api + "/analysis/intersect", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(request)
});
const body = await response.json();
if (!response.ok) throw new Error(JSON.stringify(body.detail));
console.log(body.results);
```

本次本機資料的結果如下，量測值依顯示需求取位。

| 圖層 | 相交數 | 範圍內量測 | 前兩個 ID |
| --- | ---: | ---: | --- |
| buildings | 125 | 17,870.91 m² | 723261、1246956 |
| roads | 18 | 1,080.78 m | 104、105 |

例如 [道路 104](http://127.0.0.1:8000/api/v1/features/roads/104) 的 `properties.fclass` 是 `tertiary`。同一地點的 [設施 10479](http://127.0.0.1:8000/api/v1/features/pois/10479) 可由 `properties.classifications` 查看名稱與分類。

## 幾何和分頁

- `geometry` 使用 GeoJSON Polygon 或 MultiPolygon 的幾何物件。從 Feature 取出 `feature.geometry`。先轉成 WGS84，按經度、緯度排列，每個環至少四個座標且首尾相同。支援孔洞。每次最多 10,000 個座標，含閉合點。OpenLayers 可使用 `new GeoJSON().writeGeometryObject(geometry, { featureProjection: map.getView().getProjection(), dataProjection: "EPSG:4326" })`。
- `layers` 預設為建築物與道路。選取的清單需非空，名稱不能重複。結果只含指定圖層。
- `include_feature_ids` 預設開啟。每層 ID 由小到大排列，`offset` 預設 0，`limit` 預設 1,000、上限 5,000。若某層有 `next_offset`，下一次可只傳該層與相同範圍，將 `offset` 設為該值。沒有 `next_offset` 表示已經取完。只需要統計時設 `include_feature_ids: false`，回應會省略 ID 與分頁欄位。
- 每頁的 `count` 及量測值都是整個範圍的總計，請勿跨頁再次加總。若查無物件，回傳 0，已開啟 ID 時回傳空陣列。

## 如何解讀統計

分析使用已按五省邊界裁切的原始向量資料。PostGIS 先在 EPSG:4326 做幾何交集，接著以 geography 計算橢球面積或長度，完全在研究區外會得到零筆。每個圖層的同一物件即使被孔洞或多個分析範圍分割，也只計一次，並加總相交部分。

| 圖層 | 回應欄位與邊界規則 |
| --- | --- |
| buildings、landuse、pois、provinces | `affected_area_m2` 與 `affected_area_ha`。需有正面積，點或線接觸不計 |
| roads | `affected_length_m`。包含沿邊界重合的路段，僅端點接觸不計。涵蓋所有道路分類 |
| fire_events | 計數包含邊界上的點。只代表 2022–2026 各年 8–10 月的火點觀測 |

面積為各物件相交面積的加總。不同物件若有局部重疊，合計可能超過框選面積。`landuse` 是 OSM 向量資料，與 2020 年土地覆蓋網格分開。此階段沒有套用損害比例或估算金額。

## 例外回應

| HTTP | 前端處理 |
| --- | --- |
| 404 | 指定物件不存在，確認圖層和 ID |
| 422 | 檢查輸入格式、座標、自交、孔洞、圖層或分頁參數 |
| 503 | 圖層尚未匯入或空間資料庫不可用。請勿顯示為零損失 |
| 504 | 單次 SQL 超過資料庫的 5 秒限制。可縮小範圍後重試，僅降低 ID 筆數仍會計算完整統計 |
