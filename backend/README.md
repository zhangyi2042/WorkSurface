# WorkSurface - Python 后端

基于 FastAPI + LM Studio 的本地 AI 文档生成服务。

## 快速开始

### 1. 安装依赖
```bash
pip install -r requirements.txt
```

### 2. 配置 LM Studio
确保 LM Studio 正在运行（默认端口 `1234`）。

如需修改地址，编辑 `main.py` 顶部的 `LM_STUDIO_URL`：
```python
LM_STUDIO_URL = "http://localhost:1234/v1"
```

### 3. 启动服务
```bash
python main.py
```

服务默认运行在 `http://localhost:728`。

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查 |
| POST | `/generate` | 流式生成文档 |

### POST /generate 请求体
```json
{
  "prompt": "你的输入内容",
  "type": "meeting"   // 或 "report"
}
```

### 响应
- `text/plain` 流式输出，逐块返回 AI 生成的文本

## 技术栈

- **FastAPI** — Web 框架
- **httpx** — HTTP 客户端（异步）
- **uvicorn** — ASGI 服务器
- **LM Studio** — 本地大模型服务
