# WorkSurface - Python 后端

基于 FastAPI 的本地办公工作台后端，负责智能对话、文档生成、报告生成、多媒体处理和导出能力。

## 快速开始

### 1. 安装依赖
```bash
pip install -r requirements.txt
```

### 2. 配置模型服务
确保文本模型服务可用，例如 vLLM 或兼容 OpenAI Chat Completions 协议的服务。

默认可通过环境变量配置：
```bash
set VLLM_URL=http://127.0.0.1:8000/v1
set VLLM_MODEL=qwen3.6-27b
```

### 3. 启动服务
```bash
python main.py
```

服务默认运行在 `http://localhost:728`。

## 主要能力

- `/chat`：智能对话、联网检索、桌面 Agent、导出
- `/document`：文档生成与文件上传分析
- `/report`、`/report-studio/*`：报告生成与报告工作台
- `/media/*`：提示词扩写、图片生成、去水印、打卡水印、批量水印、照片名单识别（按文件名检索真实地址）
- `/export`：导出 Word / Excel / 其他产物
- `/chat-history/*`：对话历史持久化

## 运行数据目录

为了避免把上传文件、生成图片和工作区样本混入源码树，后端运行数据默认单独存放：

- 开发环境默认目录：`<project-root>/.worksurface-data/backend/`
- 打包环境目录：由 Electron 注入到用户数据目录

常见子目录：

- `uploads/`
- `generated_media/`
- `chat_history/`
- `report_studio/workspaces/`
- `report_studio/galleries/`

这些目录都属于运行时数据，不应作为源码内容提交。

## 技术栈

- **FastAPI** — Web 框架
- **httpx** — HTTP 客户端（异步）
- **uvicorn** — ASGI 服务器
- **vLLM / 兼容模型服务** — 文本生成
- **ComfyUI** — 图片生成与编辑
