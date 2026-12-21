@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在依 content/ 與 static/ 重新建置網站...
echo.
python build.py
echo.
if errorlevel 1 (
    echo [錯誤] 建置失敗，請確認已安裝 Python 3 並檢查上方錯誤訊息。
) else (
    echo 完成！可直接開啟 dist\index.html，或點選「預覽網站.bat」開啟即時預覽。
)
echo.
pause
