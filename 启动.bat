@echo off
chcp 65001 >nul
echo.
echo   A股卡脖子选股器 启动中...
echo   浏览器打开 http://localhost:5000
echo.
"C:\Users\cp\AppData\Local\Python\bin\python.exe" "%~dp0web_app.py"
pause
