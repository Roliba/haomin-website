@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在啟動本機預覽伺服器（修改 content/ 或 static/ 存檔後會自動重建）...
echo.
python build.py --serve
if errorlevel 1 (
    echo.
    echo [錯誤] 啟動失敗，請確認已安裝 Python 3。
    pause
)
