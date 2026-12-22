# Kalimantan 野火影響評估系統

後端使用 FastAPI、PostgreSQL 17、PostGIS 與 pgAdmin。可匯入五省圖資、裁切土地覆蓋網格、管理估價參數、提供向量圖磚，並依自訂多邊形計算相交物件、面積與道路長度。第四階段提供圈選範圍全燒情境的經濟損失估算。

## 第一次啟動

安裝 Python 3 和 Docker Compose，啟動 Docker Desktop 或 Docker Engine。在專案根目錄執行

```sh
python3 scripts/init_env.py
docker compose up -d --build --wait
docker compose ps
```

初始化腳本會從 `.env.example` 產生本機專用的 `.env`，為三個帳號分別產生隨機密碼。已有 `.env` 時會保留原檔。不要提交或分享 `.env`。

| 服務 | 預設位置 | 用途 |
| --- | --- | --- |
| FastAPI | [Swagger UI](http://127.0.0.1:8000/docs) | 瀏覽與測試 API |
| OpenAPI | [openapi.json](http://127.0.0.1:8000/openapi.json) | 前端串接規格 |
| 健康檢查 | [GET /api/v1/health](http://127.0.0.1:8000/api/v1/health) | 確認 API 能透過應用程式帳號執行 PostGIS 函式 |
| pgAdmin | [管理介面](http://127.0.0.1:5050) | 瀏覽資料庫 |
| PostgreSQL | `127.0.0.1:5432` | 供 QGIS 等本機用戶端使用 |

服務連接埠只綁定本機。若有衝突，調整 `.env` 的 `API_PORT`、`PGADMIN_PORT` 或 `POSTGRES_PORT` 後重新執行 `docker compose up -d --wait`。容器間固定透過 `db:5432` 通訊。

## 連接資料庫

1. 用 `.env` 的 `PGADMIN_DEFAULT_EMAIL` 和 `PGADMIN_DEFAULT_PASSWORD` 登入 pgAdmin。
2. 展開 **Servers → Kalimantan WebGIS**，需要密碼時輸入 `POSTGRES_PASSWORD`。選擇 `webgis_db`，在 Query Tool 執行 `SELECT PostGIS_Full_Version();`。
3. API 使用獨立的非管理員帳號 `webgis_app` 和 `APP_DB_PASSWORD`。後續建立資料表時，請在 migration 中授予此帳號所需權限。

PostgreSQL 的 `database/init/` 和 pgAdmin 預設帳號設定只在各自的資料卷首次初始化時套用。修改 `.env` 不會更新既有資料庫或 pgAdmin 密碼。請保留原始密碼，變更時同步更新服務內的帳號。

## 匯入研究區資料

啟動 Compose 後，依 [圖資準備與驗證說明](docs/data.md) 準備原始檔並執行匯入。原始圖資與本機資料卷均不隨 Git 發布。只需要 API 開發環境時，仍可直接使用健康檢查及 Swagger。

## 第三階段空間分析

先以 `GET /api/v1/layers` 確認已匯入的圖層。在 [Swagger UI](http://127.0.0.1:8000/docs) 中展開 `POST /api/v1/analysis/intersect`，點選 **Try it out**，直接執行預填的南加里曼丹範例。回傳的 ID 可用於圖磚標示與 `GET /api/v1/features/{layer}/{feature_id}` 屬性查詢。

請參閱 [前端串接與分析規則](docs/analysis.md)，了解座標格式、分頁、量測單位和邊界處理。

## 第四階段經濟損失估算

從第三階段升級請在根目錄執行 `docker compose up -d --build --wait api`，安裝土地覆蓋分析所需套件。沿用原有空間資料、2025 年估價參數與第二階段登錄的網格，無須重匯。

在 [Swagger UI](http://127.0.0.1:8000/docs) 測試 `POST /api/v1/analysis/impact`。僅估算圈內建築占地、符合條件的道路長度和可計價的土地。使用 `GET /api/v1/costs` 查閱單價與適用範圍。請先閱讀 [情境、計價與前端顯示說明](docs/impact.md)。

## 開發和驗證

```sh
curl -i http://127.0.0.1:8000/api/v1/health
docker compose exec -T api python -m pytest -q -p no:cacheprovider
docker compose logs --tail=60 api db pgadmin
```

正常時健康檢查回傳 HTTP 200 和 `{"status":"ok","postgis":"ok"}`。當 API 正在執行但 PostgreSQL 或 PostGIS 無法使用時，會回傳 HTTP 503。測試包含實際資料庫連線、模擬連線失敗、OpenAPI 與 CORS。

- 前端預設允許 `http://localhost:5173` 和 `http://127.0.0.1:5173`。若使用其他來源，請將完整來源加入 `CORS_ORIGINS` 的 JSON 陣列，然後重建 API 容器設定。
- 修改 `backend/app/` 會自動重新載入 API。測試檔也會同步掛載。更新 Python 套件時，在 `backend/` 執行 `uv add 套件名稱` 並一併提交 `pyproject.toml` 和 `uv.lock`，再回到根目錄執行 `docker compose up -d --build --wait`。
- `docker compose down` 可停止並移除容器，保留資料卷。使用 `docker compose up -d --wait` 再次啟動。
