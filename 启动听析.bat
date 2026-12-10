@echo off
chcp 65001 >nul
cd /d "%~dp0"
set HF_HUB_DISABLE_XET=1
echo ======================================================
echo   听析 (HearParse) · 实时会议需求助手
echo   启动后会自动打开浏览器控制台: http://127.0.0.1:8765
echo ======================================================
start "" http://127.0.0.1:8765
python -m backend.server
pause
