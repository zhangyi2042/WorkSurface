@echo off
chcp 65001 >nul
echo ========================================
echo   WorkSurface - 一键启动
echo ========================================
echo.

REM 检查 Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.9+
    pause
    exit /b 1
)

REM 检查 Node.js
node --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Node.js，请先安装 Node.js 18+
    pause
    exit /b 1
)

echo [1/4] 安装 Python 依赖...
cd backend
pip install -r requirements.txt >nul 2>&1
if errorlevel 1 (
    echo [警告] pip 安装失败，请手动运行: cd backend ^&^& pip install -r requirements.txt
) else (
    echo       ✅ Python 依赖已安装
)
cd ..

echo.
echo [2/4] 检查 Node.js 依赖...
if not exist "node_modules" (
    echo       正在安装 Node.js 依赖...
    npm install >nul 2>&1
    if errorlevel 1 (
        echo [警告] npm install 失败，请手动运行: npm install
    ) else (
        echo       ✅ Node.js 依赖已安装
    )
)

echo.
echo [3/4] 启动 Python 后端 (localhost:8000)...
start /B cmd /c "cd backend ^&^& python main.py"
timeout /t 2 >nul

echo.
echo [4/4] 启动 Next.js 前端 (localhost:3000)...
start "" npm run dev

echo.
echo ========================================
echo   ✅ 全部启动完成！
echo   - Python 后端: http://localhost:8000
echo   - Next.js 前端: http://localhost:3000
echo   - Electron 桌面版: npm run electron:dev
echo ========================================
echo.
pause
