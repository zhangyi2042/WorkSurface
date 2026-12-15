---
name: 图片抠图
description: 去除图片背景、生成透明底 PNG（抠图/抠像/去背景/换透明底）
keywords: 抠图, 抠像, 去背景, 透明背景, 透明底, remove background, matting
---

用户要求抠图、去背景、透明底时，按以下流程执行：

1. **优先使用 image_matting 工具**，传入 input_path 即可完成：
   - 用户上传的图片一般在 uploads/ 目录；路径不确定时先用 list_dir 确认文件名
   - 不指定 output_path 时，默认在输入同目录生成 `原名_nobg.png`
2. **工具内部已处理依赖**：未安装 rembg 时会请求授权并自动安装；首次运行需下载约 170MB 模型，耗时较长属正常，提前告知用户耐心等待
3. **工具失败时的兜底排查**（用 run_command 逐步验证）：
   - `python -c "import rembg"` 确认依赖是否装好
   - 安装失败（常见于 Python 3.13+ 无 onnxruntime 预编译包）：建议用户改用 Python 3.11/3.12 环境执行 `python -m pip install rembg`，装好后重试
   - 模型下载失败（网络受限）：让用户手动下载 u2net.onnx 放入 `C:\Users\<用户名>\.u2net\` 后重试
4. 完成后把输出文件的完整路径告诉用户，说明背景已透明

要求：
- 不要向用户索要 base64 或图片内容，直接操作文件路径
- 批量抠图时逐个调用 image_matting，不要自己写 Python 脚本绕过工具
