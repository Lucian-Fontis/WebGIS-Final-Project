# 維護者製作組員資料包

一般組員只需依照 [README](../README.md) 啟動。本頁描述如何從已驗證的來源環境發行新快照。

1. 確認本機的七個向量來源、價格、圖層對照和 `data/processed/lulc/kalimantan_2020.tif` 均已就緒。備份時不要同時更新網格或資料庫。先確認團隊有權分享該版本圖資。
2. 在專案根目錄執行 `python3 scripts/package_team_data.py`。維護端需 Python 3.11 以上與運作中的 `db`。腳本使用容器內的 pg_dump 和 Python 標準函式庫。
3. `data/releases/` 會產生配對的 ZIP 與 SHA-256 清單。ZIP 只含指定的專案資料表、檢視表及索引的 PostgreSQL 備份和已處理的 COG。匯出排除角色、權限、原始圖資、pgAdmin 設定及密碼。不要分享整個開發目錄、Docker 資料卷或 `.env`。
4. 更新 `database/bootstrap/team.sha256` 為該版本清單，並更新 README 與 `data/team/README.md` 中的檔名。清單隨程式碼提交，ZIP 透過團隊選定的管道獨立提供。只接受符合這份清單的快照。若 schema 有異動，請同步更新匯出清單與還原驗證。
5. 使用全新專案名稱、獨立連接埠及空白資料卷做驗收。只放 ZIP，不放維護者的 `.env`。執行 `docker compose up -d --build`，再執行 `docker compose exec -T api python -m pytest -q -p no:cacheprovider`。重跑啟動命令，確認 `docker compose logs --tail=4 restore` 有跳過還原的紀錄。
6. 切換快照時，先備份原有資料，另用新的工作目錄、Docker Compose 專案名稱及未使用的連接埠，例如 `docker compose -p kalimantan-next up -d --build`。預設專案名稱是固定的，僅換工作目錄仍會共用資料卷。舊環境須保留原本對應的網格。

自動還原會先確認專案資料表不存在，再建立三個 schema。PostGIS 及本機角色由資料庫入口腳本建立。匯入後僅授予 `webgis_app` 讀取指定 schema 的權限，並以該角色檢查筆數、圖例、成本及空間索引。交易成功提交後執行 ANALYZE。更新既有資料庫時，請另行規劃 migration，不要以換 ZIP 的方式覆蓋。
