"""智能文件整理模块 - 使用 AI 分析文件名和格式，自动分类到文件夹"""
import os
import sys
import shutil
from pathlib import Path
from typing import List, Dict, Any
import httpx

from shared_vllm import DEFAULT_VLLM_URL, resolve_model_id as _resolve_model_id
from reasoning_utils import apply_reasoning_depth_settings

# 设置标准输出编码为 UTF-8（解决 Windows 控制台 GBK 编码问题）
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')


async def analyze_and_organize_files(
    directory_path: str,
    vllm_url: str = None,
    model: str | None = None,
    reasoning_depth: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    max_tokens: int = 4096,
) -> Dict[str, Any]:
    """
    分析目录中的文件并使用 AI 智能分类到文件夹
    
    Args:
        directory_path: 要整理的目录路径
        vllm_url: vLLM API 地址（可选，默认使用 DEFAULT_VLLM_URL）
        
    Returns:
        包含整理结果的字典
    """
    print("\n" + "="*80)
    print("[ORGANIZE] 开始智能整理文件")
    print("="*80)
    
    try:
        # 使用传入的 AI 地址或默认地址
        ai_url = vllm_url or DEFAULT_VLLM_URL
        print(f"[DEBUG] 使用 AI 地址: {ai_url}")
        print(f"[DEBUG] 整理目录: {directory_path}")
        
        # 获取目录中的所有文件（包括子目录）
        dir_path = Path(directory_path)
        if not dir_path.exists():
            print(f"[ERROR] 目录不存在: {directory_path}")
            return {"success": False, "error": "目录不存在"}
        
        # 获取目录中的所有文件（仅根目录，不包括子目录）
        all_files = []
        for file in dir_path.iterdir():
            if file.is_file():
                all_files.append(file)
        
        if not all_files:
            return {"success": True, "message": "目录为空", "organized": 0}
        
        # 提取文件信息（只传递文件名，不传递格式）
        file_infos = []
        for file in all_files:
            relative_path = file.relative_to(dir_path)
            file_infos.append({
                "name": file.name,
                "stem": file.stem,  # 不含扩展名的文件名
                "relative_path": str(relative_path),  # 相对路径
                "parent_folder": str(relative_path.parent) if relative_path.parent != Path('.') else ''
                # 注意：不传递 extension，避免 AI 按格式分类
            })
        
        print(f"[DEBUG] 找到 {len(file_infos)} 个文件需要整理")
        
        if len(file_infos) == 0:
            print("[WARN] 没有找到需要整理的文件（可能所有文件都已在分类文件夹中）")
            return {"success": True, "message": "没有需要整理的文件", "organized": 0, "total": 0, "categories": []}
        
        # 调用 AI 分析并生成分类方案（传入 AI 地址）
        print("\n[AI] 开始调用 AI 进行文件分类...")
        categories = await ai_analyze_files(
            file_infos,
            ai_url,
            model=model,
            reasoning_depth=reasoning_depth,
            temperature=temperature,
            top_p=top_p,
        )
        
        if not categories:
            print("[ERROR] AI 返回空分类结果")
            return {"success": False, "error": "AI 分析失败，未返回分类结果"}
        
        print(f"[DEBUG] AI 返回的分类: {categories}")
        
        if not categories or len(categories) == 0:
            print("[ERROR] AI 返回的分类为空")
            return {"success": False, "error": "AI 分类结果为空"}
        
        # 执行文件移动
        print(f"\n[MOVE] 开始移动文件到 {len(categories)} 个分类文件夹...")
        organized_count = 0
        errors = []
        moved_files = set()  # 记录已移动的文件，避免重复
        
        for category_name, file_names in categories.items():
            # 创建分类文件夹
            category_dir = dir_path / category_name
            category_dir.mkdir(exist_ok=True)
            
            # 移动文件
            for file_name in file_names:
                # 在所有文件中查找匹配的文件
                src_file = None
                for file_info in file_infos:
                    if file_info['name'] == file_name and file_info['relative_path'] not in moved_files:
                        src_file = dir_path / file_info['relative_path']
                        break
                
                if src_file and src_file.exists():
                    try:
                        dst_file = category_dir / file_name
                        print(f"[DEBUG] 移动文件: {src_file.name} -> {category_name}/{file_name}")
                        shutil.move(str(src_file), str(dst_file))
                        moved_files.add(file_info['relative_path'])
                        organized_count += 1
                        print(f"[OK] 成功移动: {file_name} (已整理 {organized_count}/{len(all_files)})")
                    except Exception as e:
                        error_msg = f"移动 {file_name} 失败: {str(e)}"
                        print(f"[ERROR] {error_msg}")
                        errors.append(error_msg)
                else:
                    print(f"[WARN] 未找到文件或文件不存在: {file_name}")
        
        print(f"\n[OK] 智能整理完成！")
        print(f"   - 总文件数: {len(all_files)}")
        print(f"   - 已整理: {organized_count}")
        print(f"   - 分类数: {len(categories)}")
        print(f"   - 错误数: {len(errors)}")
        print("="*80 + "\n")
        
        return {
            "success": True,
            "organized": organized_count,
            "total": len(all_files),
            "categories": list(categories.keys()),
            "errors": errors
        }
        
    except Exception as e:
        import traceback
        error_msg = f"整理失败: {str(e)}"
        print(f"\n[ERROR] 智能整理异常:")
        print(f"   - 错误信息: {error_msg}")
        print(f"   - 堆栈跟踪:\n{traceback.format_exc()}")
        print("="*80 + "\n")
        return {"success": False, "error": error_msg}


async def ai_analyze_files(
    file_infos: List[Dict[str, str]],
    vllm_url: str,
    model: str | None = None,
    reasoning_depth: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
) -> Dict[str, List[str]]:
    """
    使用 AI 分析文件列表，根据文件名推断内容类型并分类
    
    Args:
        file_infos: 文件信息列表，每个包含 name, stem, relative_path, parent_folder（不包含 extension）
        
    Returns:
        分类字典：{文件夹名: [文件名列表]}
    """
    try:
        # 构建提示词 - 强调按内容主题分类，而非文件格式
        files_description = "\n".join([
            f"- {f['name']}"  # 只展示文件名，不展示格式
            for f in file_infos
        ])
        
        prompt = f"""请分析以下文件列表，仅根据**文件名称**推断其内容主题，将它们智能分类到合适的文件夹中。

**重要：不要按文件格式（如 .docx、.pdf）分类，而要按文件的内容主题分类！**

文件列表：
{files_description}

分类原则：
1. **按内容主题分类**，例如但不限于：
   - 会议纪要（文件名包含：会议、纪要、讨论、评审等）
   - 工作报告（文件名包含：报告、总结、汇报、月度、年度等）
   - 财务报表（文件名包含：财务、预算、决算、账目、收支等）
   - 技术文档（文件名包含：技术、架构、API、设计、方案等）
   - 合同协议（文件名包含：合同、协议、签约、条款等）
   - 项目资料（文件名包含：项目、计划、进度、需求等）
   - 人事行政（文件名包含：人事、招聘、考勤、制度等）
   - 培训资料（文件名包含：培训、课件、学习、教程等）

2. **从文件名关键词推断内容**：
   - "2024年Q1销售报告" → 工作报告
   - "产品评审会议纪要" → 会议纪要
   - "年度财务预算表" → 财务报表
   - "系统架构设计文档" → 技术文档

3. 文件夹名称要简洁明了，使用中文
4. 相似主题的文件放在同一个文件夹
5. 如果文件数量少（少于10个），可以减少文件夹数量（2-3个即可）
6. 无法判断的文件归为"其他文档"

请以 JSON 格式返回分类结果，格式如下：
{{
  "会议纪要": ["2024-01会议记录.docx", "产品评审会议.docx", "周例会纪要.txt"],
  "工作报告": ["月度报告.pdf", "年度总结.docx", "Q1工作汇报.pptx"],
  "财务报表": ["2024预算表.xlsx", "12月收支明细.csv"]
}}

**只返回 JSON，不要其他文字。**"""

        # 调用 vLLM API（使用传入的地址）
        print(f"[DEBUG] 调用 AI API: {vllm_url}/chat/completions")
        print(f"[DEBUG] 提示词长度: {len(prompt)} 字符")
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": _resolve_model_id(model),
                    "messages": [
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": 0.3 if temperature is None else temperature,
                    "top_p": top_p,
                    "max_tokens": max_tokens,
                },
                reasoning_depth,
            )
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json=request_payload,
                headers={"Content-Type": "application/json"}
            )
            
            print(f"[DEBUG] AI API 响应状态: {response.status_code}")
            
            if response.status_code != 200:
                print(f"AI API 调用失败: {response.status_code}")
                return _fallback_categorization(file_infos)
            
            result = response.json()
            content = result["choices"][0]["message"]["content"]
            
            print(f"[DEBUG] AI 返回内容:\n{content[:500]}...")  # 只打印前500字符
            
            # 解析 JSON
            import json
            # 尝试提取 JSON（可能包含在代码块中）
            json_str = content.strip()
            if "```json" in json_str:
                json_str = json_str.split("```json")[1].split("```")[0].strip()
            elif "```" in json_str:
                json_str = json_str.split("```")[1].split("```")[0].strip()
            
            categories = json.loads(json_str)
            
            print(f"[DEBUG] 解析后的分类结果: {categories}")
            
            # 验证结果
            if not isinstance(categories, dict):
                print(f"[ERROR] 分类结果不是字典类型: {type(categories)}")
                return _fallback_categorization(file_infos)
            
            return categories
            
    except Exception as e:
        print(f"AI 分析出错: {e}")
        return _fallback_categorization(file_infos)


def _fallback_categorization(file_infos: List[Dict[str, str]]) -> Dict[str, List[str]]:
    """
    备用分类方案（当 AI 失败时使用）
    按文件名关键词简单分类
    """
    categories = {}
    
    for file in file_infos:
        name_lower = file['name'].lower()
        stem_lower = file.get('stem', '').lower()  # 不含扩展名的文件名
        
        # 根据文件名关键词分类
        if any(kw in name_lower for kw in ['会议', '纪要', '讨论', '评审', 'meeting']):
            category = "会议纪要"
        elif any(kw in name_lower for kw in ['报告', '总结', '汇报', '月度', '年度', 'report']):
            category = "工作报告"
        elif any(kw in name_lower for kw in ['财务', '预算', '决算', '账目', '收支', 'finance']):
            category = "财务报表"
        elif any(kw in name_lower for kw in ['技术', '架构', 'api', '设计', '方案', 'tech']):
            category = "技术文档"
        elif any(kw in name_lower for kw in ['合同', '协议', '签约', '条款', 'contract']):
            category = "合同协议"
        elif any(kw in name_lower for kw in ['项目', '计划', '进度', '需求', 'project']):
            category = "项目资料"
        elif any(kw in name_lower for kw in ['人事', '招聘', '考勤', '制度', 'hr']):
            category = "人事行政"
        elif any(kw in name_lower for kw in ['培训', '课件', '学习', '教程', 'training']):
            category = "培训资料"
        else:
            category = "其他文档"
        
        if category not in categories:
            categories[category] = []
        categories[category].append(file['name'])
    
    return categories
