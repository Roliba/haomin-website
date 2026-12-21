# HAOMIN 藝術家個人網站

黑白、留白、響應式中英文靜態網站。採用**純 Markdown 資料檔 + 零套件 Python 建置腳本**（僅使用 Python 3 標準函式庫），不需安裝 Node.js 或任何第三方套件。

---

## 資料夾結構

| 路徑 | 用途 |
| --- | --- |
| `content/site.md` | 網站基本資料、首頁簡介、聯絡信箱與社群連結 |
| `content/works/*.md` | 各件作品的中英文介紹、媒材、影片與延伸圖片（檔名數字決定順序） |
| `content/other-works.md` | 作品頁底部的「其他作品 / More works」清單 |
| `content/cv.md` | 個人簡介、學歷、展覽、演出、獎項、工作經歷 |
| `content/collaborations.md` | 合作計畫清單 |
| `static/images/` | 網站上線使用的作品圖片（請放壓縮後的網頁圖） |
| `static/style.css` | 全站樣式（已格式化，可直接微調排版與字體） |
| `build.py` | 一鍵從 `content/` + `static/` 產出整個 `dist/`（含自動監聽預覽） |
| `dist/` | **自動產出**的最終網站成品（不要手動修改這裡的 HTML） |
| `作品素材/` | 原始高畫質照片、影片、PDF 等工作原檔（已由 `.gitignore` 排除，不會上線） |

---

## 平常怎麼編輯最順手

### 1. 邊改邊看（推薦）
雙擊 **`預覽網站.bat`**（或在終端機執行 `python build.py --serve`）：
- 會自動建置 `dist/` 並用瀏覽器開啟 `http://127.0.0.1:8000/`。
- 接著直接打開 `content/` 裡任何 `.md` 檔（用 VS Code、Obsidian、記事本都可以）修改存檔，程式會自動重建 `dist/`，在瀏覽器按 **F5** 就能看到最新畫面。

### 2. 只重新產出網站
雙擊 **`建置網站.bat`**（或執行 `python build.py`），就會更新 `dist/` 裡全部中英文頁面，並檢查有沒有漏放的圖片。

### 3. 新增一件作品的步驟
1. 把壓縮後的網頁圖片放到 `static/images/`（建議寬度 1600px 以內、JPG/WebP 格式，檔案小載入快）。
2. 複製 `content/works/_新增作品範本.md`，改名為例如 `00-my-new-work.md`（檔名不可用 `_` 開頭；數字越小排越前面）。
3. 把裡面的 `draft: true` 改成 `draft: false`（或刪掉那行），填寫中英文標題、媒材、介紹。
4. 如果想讓這件作品出現在首頁「精選作品」，把 `featured: true` 打開。
5. 執行 `建置網站.bat`（或存檔讓 `預覽網站.bat` 自動重建），作品列表、獨立頁、英文版與「上一件／下一件作品」導覽會全部自動更新。

---

## GitHub Pages 上線流程

> **重要提醒**：`.gitignore` 已自動排除 `作品素材/`、`*.pdf`、`*.pages` 與 `內容整理說明.md`，避免將原始履歷（含電話）或大檔推上公開專案。
> 另外，**不建議直接在 Google Drive（`G:\`）內初始化 `.git`**（雲端同步容易造成 `.git` 衝突），建議依以下步驟在本機資料夾管理 Git。

### 第一次上線（約 5 分鐘）

1. **建立 GitHub Repository**
   - 登入 GitHub，點右上角 **+** → **New repository**。
   - 名稱可填 `haomin-website`（若想用 `你的帳號.github.io` 根網址，名稱就填 `<你的帳號>.github.io`）。
   - 選擇 **Public**，不要勾選任何初始化檔案，點 **Create repository**。

2. **將網站原始碼推上 GitHub（二選一）**
   - **方法 A｜用 GitHub Desktop（圖形介面，最簡單）**：
     1. 安裝 [GitHub Desktop](https://desktop.github.com/) 並登入 GitHub。
     2. 在本機建立乾淨資料夾（例如 `C:\Projects\haomin-website`），把這個資料夾裡的 `content/`、`static/`、`.github/`、`build.py`、`.gitignore`、`README.md`、`建置網站.bat`、`預覽網站.bat` 複製過去（**不需要**複製 `作品素材/` 和 `.pdf`）。
     3. 在 GitHub Desktop 選 `File → Add local repository` 或先 Clone 剛建好的 repo，把上述檔案放進去後，點 **Commit to main** → **Push origin**。
   - **方法 B｜用 Git 指令（需先安裝 Git for Windows）**：
     ```powershell
     cd C:\Projects\haomin-website
     git init -b main
     git add .
     git commit -m "Initial portfolio site"
     git remote add origin https://github.com/<你的帳號>/haomin-website.git
     git push -u origin main
     ```

3. **開啟 GitHub Pages 自動部署**
   - 進入該 repository 的 **Settings → Pages**。
   - 在 **Build and deployment → Source** 選擇 **GitHub Actions**。
   - 到上方分頁 **Actions → Publish portfolio to GitHub Pages**，確認執行成功（或按 **Run workflow** 手動觸發）。
   - 完成後，Settings → Pages 會顯示正式網址（例如 `https://<你的帳號>.github.io/haomin-website/`）。

### 上線之後怎麼更新？
- **在電腦改完推上去**：改 `content/` 或 `static/` → 本機預覽確認 → Commit & Push，GitHub Actions 會自動執行 `python3 build.py` 並在約 30 秒內更新線上網站。
- **臨時只改幾個字（免開電腦）**：直接在 GitHub 網頁點開 `content/cv.md` 或某件作品的 `.md` 按右上角鉛筆編輯並 Commit，GitHub Actions 一樣會自動重新建置並發布！

---

## 綁定自訂網域（例如 `haomin.com`）

需先向網域商（如 Cloudflare、Namecheap、Gandi、Porkbun）確認購買並擁有該網域：
1. 到 GitHub repository 的 **Settings → Pages → Custom domain** 填入網域（例如 `haomin.com`）。
2. 依 [GitHub 官方 DNS 設定文件](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site) 在網域商後台設定四筆 `A` 紀錄（指向 GitHub Pages IP）與 `www` 的 `CNAME` 紀錄。
3. 待 DNS 生效並自動核發 SSL 憑證後，勾選 **Enforce HTTPS**。
4. 正式上線確定網址後，可視需求再補上 `sitemap.xml` 與 Google Search Console 登錄。
