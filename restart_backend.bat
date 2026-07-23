@echo off
chcp 65001 >nul
echo ========================================
echo   重启 PPT 导出后端服务
echo ========================================
echo.

echo [1/3] 停止现有的 Python 进程...
taskkill /F /IM python.exe 2>nul
if %errorlevel% equ 0 (
    echo     ✓ 已停止 Python 进程
) else (
    echo     ℹ 没有运行中的 Python 进程
)
echo.

echo [2/3] 等待 2 秒...
timeout /t 2 /nobreak >nul
echo.

echo [3/3] 启动后端服务...
cd /d "%~dp0backend"
start "WorkSurface Backend" python main.py
echo     ✓ 后端服务已启动

echo.
echo ========================================
echo   后端服务重启完成！
echo   请查看新打开的窗口确认服务状态
echo ========================================
pause
