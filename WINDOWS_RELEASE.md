# WorkSurface Windows 发布说明

## 目标

当前仓库已补齐安装版所需的基础发布文件。按当前约束，安装包内集成的“程序依赖”包括：

1. Electron 桌面端本体
2. 前端静态产物
3. Python 后端可执行文件
4. LibreOffice 安装器与安装逻辑

发布链路为：

1. 前端使用 `Next.js static export` 产出 `out/`
2. Electron 安装版直接加载本地 `out/index.html`
3. Python 后端使用 `PyInstaller` 打成独立可执行目录
4. `electron-builder` 将前端产物、后端可执行文件和资源一起打成 NSIS 安装包

## 关键文件

- `next.config.mjs`: 静态导出配置
- `electron/main.js`: 开发态 / 发布态启动分流
- `backend/launch.py`: 后端发布入口
- `backend/WorkSurfaceBackend.spec`: PyInstaller 构建文件
- `backend/requirements-release.txt`: 发布构建依赖
- `scripts/build-backend.ps1`: 后端构建脚本
- `scripts/verify-windows-build-prerequisites.js`: 检查 `electron-builder` 所需的符号链接权限
- `scripts/prepare-electron-cache.js`: 编译前自动从桌面复制 Electron 压缩包到缓存和本地 `electronDist`
- `scripts/prepare-libreoffice-installer.js`: 编译前自动从桌面复制 LibreOffice 安装器
- `scripts/verify-libreoffice-installer.js`: LibreOffice 安装器构建前校验
- `build/installer.nsh`: NSIS 自定义安装逻辑
- `build/dependencies/`: 放置随包分发的 LibreOffice 安装器
- `.env.release.example`: 发布环境变量示例

## 构建命令

```powershell
npm install
npm run electron:build
```

构建成功后，安装包默认输出到 `release/` 目录。
PyInstaller 生成的后端可执行目录位于项目根的 `dist/WorkSurfaceBackend/`。

## Electron 本地分发包

发布构建前，默认会先自动在当前用户桌面查找与当前 `package.json` 中 Electron 版本匹配的压缩包，例如：

- `electron-v25.9.8-win32-x64.zip`

若找到，会自动复制到：

- Electron 缓存目录
- `build/electron-dist/`

当前打包配置已显式指定 `electronDist=build/electron-dist`，因此构建会优先直接使用本地压缩包，而不是依赖缓存命中来避免下载。

## LibreOffice 集成安装

发布构建前，默认会先自动在当前用户桌面查找以下固定文件名：

- `LibreOffice_x64.msi`
- `LibreOffice_x64.exe`

若找到，会自动复制到 `build/dependencies/` 后再继续构建。

如果桌面上没有，再要求你手动将 LibreOffice 安装器放到：

- `build/dependencies/LibreOffice_x64.msi`
- 或 `build/dependencies/LibreOffice_x64.exe`

当前构建脚本会在打包前强校验该文件是否存在；缺失时会直接终止构建。

安装版运行时会执行以下逻辑：

1. 检查目标机器是否已存在 LibreOffice
2. 若未检测到，则自动启动安装包内置的 LibreOffice 安装器
3. 若安装完成后仍未检测到 LibreOffice，则终止 WorkSurface 安装

建议优先使用 `LibreOffice_x64.msi`，因为静默安装参数更稳定；若使用 `.exe`，需要确保它支持 `/quiet /norestart`。

## 构建前提

- Windows x64
- Node.js 与 npm 可用
- Python 可用，并能执行 `python -m pip`
- 当前终端具备创建符号链接权限：建议开启 Windows 开发者模式，或以管理员权限启动 PowerShell / Trae
- 若想跳过 Electron 在线下载，可提前把对应版本的 Electron 压缩包放到桌面
- `build/dependencies/` 中已放入 LibreOffice x64 安装器
- 目标机器如果需要模型推理，需自行提供可访问的 LM Studio / ComfyUI 服务地址

## 运行时目录

安装版运行后，后端写入数据会落到 Electron `userData` 目录，而不是安装目录，避免 `Program Files` 权限问题。主要包括：

- `uploads`
- `generated_media`
- `report_studio/workspaces`
- `report_studio/galleries`
- `chat_history`

## 运行时边界

- 安装包已经内置程序运行所需依赖，不要求目标机器预装 Python、Node.js 或 LibreOffice。
- LM Studio 与 ComfyUI 不随安装包分发，程序会直接调用你配置的服务地址。
- 如果目标机器无法访问对应的 LM Studio / ComfyUI 服务，涉及模型推理的功能仍然不可用。

这些属于外部 AI 服务边界，不在当前安装包集成范围内。
