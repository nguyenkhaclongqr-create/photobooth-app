@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ====================================================
echo   PHOTOBOOTH STUDIO WEB APP - DANG KHOI DONG...
echo ====================================================
echo.
echo   Trang Khach Hang : http://localhost:8000
echo   Trang Quan Tri   : http://localhost:8000/admin
echo.
echo   Nhan Ctrl + C de tat ung dung.
echo ====================================================
echo.
python -m uvicorn app:app --host 0.0.0.0 --port 8000 --reload
pause
