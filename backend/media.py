"""backend/media.py - 多媒体生成 API（图片/视频）"""
import asyncio
from typing import AsyncGenerator


async def stream_media(prompt: str, media_type: str, ratio: str) -> AsyncGenerator[str, None]:
    """
    流式生成媒体内容
    
    TODO: 接入实际的图像/视频生成服务
    - 图片：Stable Diffusion / ComfyUI / DALL-E API
    - 视频：Runway / Pika / Sora API
    
    当前为占位实现，模拟延迟后返回结果
    """
    # 模拟处理时间（实际应调用 AI 模型）
    await asyncio.sleep(2)
    
    # TODO: 这里应该返回实际的图片/视频 URL
    yield f"placeholder://{prompt[:30]}"
