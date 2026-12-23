# 第二階段圖資準備

## 1. 安放原始檔

保留 ZIP 原檔。從專案根目錄執行操作。下列檔案需由組員另外取得，除放檔說明外，`data/` 已排除於 Git。

| 位置 | 內容 |
| --- | --- |
| `data/raw/boundaries/kalimantan_provinces.geojson` | 中、南、西、東、北五省 ADM1，必須含五個 shapeISO |
| `data/raw/osm/kalimantan_osm*.zip` | 放一份。壓縮檔中的 `kalimantan_osm/` 應含 `osm_building.geojson`、`osm_road.geojson`、`osm_landuse.geojson`、`osm_pois.geojson`、`osm_admin.geojson` |
| `data/raw/fire/kalimantan_fire_2022_2026_aug_oct.geojson` | 2022–2026 年每年 8–10 月的火點，時間欄位按 UTC 解讀。衛星、感測器來源待確認 |
| `data/raw/lulc/Indonesia_lulc_2020.zip` | `Indonesian_Malaysian_Hybrid_Landcover_2020.tif` 和 `colormap.txt` |

火點 CSV 的 196,149 筆經緯度、時間與 FRP 全部包含於 GeoJSON，保留作核對用。OSM 的行政區只有 Bengkayang 一筆，研究區界採用五省聯集。

## 2. 建表、匯入與驗證

一般組員請直接使用 [README 的 ZIP 啟動流程](../README.md)，不用執行本頁的手動匯入。下列步驟供從零整理原始圖資的維護者使用。

在全新環境、第一次啟動前執行 `python3 scripts/init_env.py`，並在 `.env` 將 `WEBGIS_DATA_MODE=auto` 改為 `WEBGIS_DATA_MODE=manual`。再執行 `docker compose up -d --build`。手動模式仍會初始化 PostGIS 和帳號，但不讀取 ZIP。既有資料卷請保留原始密碼，勿以新密碼取代。使用主機上的 Python 3.12 和 uv，連線埠取自本機 `.env`，不需要手動輸入密碼。原始向量須為 WGS84 經度在前、緯度在後。請預留數 GB 暫存空間。

```sh
uv venv --python 3.12 .venv
uv pip install -r scripts/requirements-import.txt
.venv/bin/python -u scripts/import_data.py
.venv/bin/python scripts/verify_data.py
```

第一次使用才需要建立虛擬環境。匯入會自動執行 `database/migrations/` 下的 SQL。可用 `.venv/bin/python scripts/migrate.py` 單獨建表、寫入單價。已套用的 SQL 有校驗碼，調整結構時另加新編號檔案。

- 要單獨載入某層可加 `--only roads` 等選項，程式會先確保五省邊界存在。用 `--help` 查看清單。
- 每層以交易和暫存表處理。逐筆讀取 GeoJSON，經 COPY 傳入 PostGIS。修復無效幾何，再依五省聯集裁切，保留符合該層維度的非空幾何。區內火點含邊界。成果使用 SRID 4326，建 GiST 索引。
- 同一份資料再次匯入會跳過。可在中斷後重跑，已完成的圖層不會重複新增。檔案內容或五省邊界改變時會停止，請規劃新版本並核對 ID 後再更換。可查 `catalog.imports` 的來源、筆數與摘要。
- API 使用唯讀角色 `webgis_app`。匯入由主機的管理腳本進行，勿把資料庫管理密碼傳給前端。

## 3. 土地覆蓋網格

需要 GDAL 3.9 以上的 `gdalwarp` 和 `gdalinfo`。macOS 可使用 QGIS 內建工具。處理過程需要解壓約 2.2 GB 的原始網格並產生暫存檔。可在向量匯入完成後獨立執行。

```sh
.venv/bin/python scripts/prepare_lulc.py
.venv/bin/python -u scripts/import_data.py --only lulc
.venv/bin/python scripts/verify_data.py --raster
```

裁切結果存於 `data/processed/lulc/kalimantan_2020.tif`，為分塊的 Cloud Optimized GeoTIFF。若成品已存在會保留，換版時須另行核對。API 容器唯讀掛載 `data/processed/`。資料庫的 `catalog.rasters` 保存相對路徑與 SHA-256，`catalog.raster_classes` 保存色表與估價對應。

網格使用 EPSG:3857，10 × 10 投影公尺，NoData 為 0，分類像元採最近鄰取樣。後續估價需用等積投影或逐像元地表面積，勿直接假設每格地表面積均為 100 平方公尺。

## 4. 供前端使用的圖磚

以 XYZ 規則請求 `GET /api/v1/tiles/{layer}/{z}/{x}/{y}.pbf`。每個圖磚只含指定圖層，來源圖層名稱與路徑的 layer 相同。座標不合法回傳 422，未達顯示層級或查無物件回傳 204。最大層級為 22。圖磚依顯示比例簡化並在邊界切割，正式分析使用 PostGIS 幾何。

| layer | 最小 z | 查詢來源 | 本次圖層物件數 |
| --- | ---: | --- | ---: |
| provinces | 0 | spatial.provinces | 5 |
| landuse | 7 | spatial.landuse_features | 13,968 |
| fire_events | 9 | spatial.fire_events | 433,240 |
| pois | 9 | spatial.poi_features | 14,801 |
| roads | 10 | spatial.roads | 508,830 |
| buildings | 13 | spatial.buildings | 3,110,672 |

用 `layer + id` 對應物件。省界以文字屬性 `id` 保存 ISO 代碼，其餘圖層使用 MVT 原生數字 ID。OSM 識別碼採原始 `fid`，火點採本次 GeoJSON 從 1 起算的順序，換版時須重新核對。圖磚樣例可用以下指令測試。

```sh
curl -fsS -o /dev/null -w '%{http_code} %{size_download}\n' http://127.0.0.1:8000/api/v1/tiles/buildings/14/13168/8194.pbf
```

`spatial.pois` 的 14,813 筆和 `spatial.landuse` 的 13,992 筆記錄保留每個分類。對應的檢視表只合併同層同 osm_id 且幾何完全一致的列，使用最小 fid 作為物件 ID，`source_ids`、`classes` 仍可追溯每個分類。這項處理不會消除不同物件之間的局部重疊。

## 5. 估價假設

成本來自計畫書第 10–12 頁，幣別為 2025 年 IDR，沿用團隊估價假設，未重新核實原始單價。四個受損情境已反映在單價中。

- `economic.building_costs` 採每平方公尺價格與預設一層樓。勿再乘 `damage_scenarios.building_ratio`。
- `economic.road_costs.idr_per_m` 由每平方公尺單價乘 5.5 公尺產生。正式估價前需確定哪些道路分類適用柏油道路成本，原始資料含步道和小徑。
- `economic.landuse_costs` 有六類每公頃單價。網格只對應農作物 5 與油棕 11、12。其餘對應留空，代表尚未估價或由其他圖層處理。樹木無法直接視為天然森林，建築及道路不重複計費。
