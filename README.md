# 動物街救援隊 V5.2 — WebGL 雲端多人版

保留 V5.1 的原生 WebGL 倉庫、時間鎖、A/B 分隊、手機手把、五次點擊彩蛋及暫定三星計分（3+3+4）。本次改動為 GitHub Pages 跨網域連線、遠端成績存檔、教師開房 PIN 和備份機制。

## 1. 上傳 GitHub Pages

將 `index.html` 放到既有 Pages 發布目錄（根目錄或 docs，依 Pages 設定）。**不能只上傳 HTML 就取得多人連線**：多人 API 需額外部署。單機試玩仍可直接開 HTML。

## 2. 部署多人 API：Render（可替換成其他 HTTPS Python 主機）

將 ZIP 解壓後的專案檔案上傳到 GitHub 儲存庫的根目錄；不要把任何密鑰寫入檔案。可與前端共用程式碼庫，成績請另用私有庫。若 Pages 使用 docs 目錄，也將 index.html 複製到 docs。

1. 登入 https://dashboard.render.com/ ，New → Web Service，連接上述程式碼庫。
2. Runtime 選 Python，Build Command：`pip install -r requirements.txt`，Start Command：`python server.py`。也可使用 `render.yaml` 建立 Blueprint。建議單一實例，因為遊戲房間存在 RAM，不能分散到多個實例。
3. Environment 設定 `HOST_PIN`（自訂不易猜的教師 PIN，勿使用真實帳密），`ALLOWED_ORIGIN`（例如 `https://yourname.github.io`，只填網域，不含 repo 路徑或末尾斜線；自訂網域則填其 origin）。如果要臨時接受多個前端可不填 ALLOWED_ORIGIN，但正式活動建議限制 origin。CORS 並不是身分驗證，PIN 與房間權杖仍必要。
4. 完成部署後取得 `https://你的服務.onrender.com`。打開 `/health` 應顯示 `service: animal-rescue-v52`。
5. 在 GitHub Pages 進入「多人遊玩」，等待室填後端網址與教師 PIN，按「測試連線」，確認成功後建立房間。A/B 主機都填同一後端與同一組別代碼，分隊各選 A、B。每組活動使用不同組別代碼（如 CAMP01、CAMP02），避免重複。
6. 手機掃 QR 即可加入，連線網址會自帶 backend 參數，不須重新輸入。可使用不同網路（有網際網路即可），但現場 Wi-Fi 品質會影響延遲。

固定後端網址（選用）：在 index.html 搜尋 `const DEFAULT_BACKEND = "";`，填入 HTTPS 網址再上傳，之後兩台主機不必重新設定。仍可在等待室覆寫。請不要在此加入 PIN、Token 或 Google 密鑰。

## 3. 成績存檔方案 A：GitHub（優先推薦給已有 GitHub 的管理者）

1. 建立另外一個 **Private repository**，例如 `animal-rescue-records`，初始化 README，確定 main 分支存在。
2. https://github.com/settings/personal-access-tokens/new 建立 fine-grained personal access token，Repository access 只選成績庫，Repository permissions → Contents: Read and write；期限設為活動需要的最短期間。不要將 Token 貼進 HTML、網址、聊天室或 commit。
3. 到 Render 的 Environment 填入：

| Key | Value |
| --- | --- |
| ARCHIVE_MODE | github |
| GITHUB_REPO | 你的帳號/animal-rescue-records |
| GITHUB_BRANCH | main |
| GITHUB_TOKEN | 你剛建立的 token（僅後端） |

儲存並部署。遊戲結算後，每隊會產生 `records/組別/房間ID.json`，第二支完成的正式隊伍檔案包含 A+B 組別總分。彩蛋也會留存但不計分。使用單檔不可變記錄避免多隊同時覆寫 record.json；重試時檢查相同檔案內容，不重複新增。請不要手動更動已上傳的同名成績檔。

## 4. 成績存檔方案 B：Google 試算表（擇一即可）

1. 新建 Google 試算表，保留私人分享設定，複製網址 `/d/` 與 `/edit` 間的 Spreadsheet ID。
2. 擴充功能 → Apps Script，將 `sheets.gs` 內容貼到 Code.gs。
3. 專案設定 → 指令碼屬性（Script Properties），新增 `SHEET_ID`（試算表 ID）、`SHEETS_SECRET`（自行生成足夠長的隨機字串，例如本機執行 `python -c "import secrets; print(secrets.token_urlsafe(32))"`）。
4. 部署 → 新增部署 → 網頁應用程式；執行身分選「我」，存取權選「任何人」（需允許匿名存取的選項），完成 Google 授權並複製 `/exec` 網址。若機構帳號限制匿名部署，請採用 GitHub 方案。試算表不用公開，Web App 透過密鑰拒絕未授權寫入。
5. Render Environment 設 `ARCHIVE_MODE=sheets`、`SHEETS_URL=剛取得的 /exec 網址`、`SHEETS_SECRET=與指令碼屬性一致的密鑰`。不要放進前端。重新部署。
6. 結算時自動建立「救援成績」工作表及欄名，一隊一列，第二支完成隊伍列帶有組別分數。相同房間 ID 重試不會新增重複列。

## 5. 儲存與測試

結算畫面會顯示伺服器回報的存檔狀態，只有遠端 API 確認後才顯示 GitHub / Google 試算表成功。失敗會每隔至少五秒重試，也可按重試按鈕。可下載本隊成績 JSON（包含原始資料；等待兩隊結算後可取得組別分），並保留瀏覽器 localStorage 備份。請使用隊員代號，不要輸入學童全名；不要公開成績庫或分享表格。

未設定遠端儲存時預設 `ARCHIVE_MODE=local`，只寫伺服器 `record.json`，結算會明確標示暫存，並非持久的雲端備份。Render 免費服務會休眠，重新啟動可能清除本地檔案與尚未結算房間。正式活動前先開啟服務測試，活動時請勿重新部署或重啟。遠端尚未確認時不要關閉結果頁，先下載備份；瀏覽器重開不會自動補傳舊備份。若需要更強的房間恢復及自動補傳，須再加入持久化資料庫及佇列。

本機啟動：`python -m pip install -r requirements.txt` 然後 `python server.py`，瀏覽 http://127.0.0.1:8000；LAN 手機使用主機區網 IP。HTTPS GitHub Pages 不可直接連 HTTP LAN API。

測試：`python test_v52.py`。測試涵蓋真實本機 HTTP API、跨網域 OPTIONS/CORS、教師 PIN、8 人房間、時間鎖、手把輸入、10 分制、彩蛋合併、成績失敗重試、QR 生成；GitHub/Sheets 遠端呼叫使用 mock，未使用真實帳戶驗證。前端 JS 已通過 Node 語法檢查。未部署實際 Render、未在實際手機測試，請先做一次正式環境驗收。遊戲 WebGL 本身沿用 V5.1，不是本次重寫範圍。
