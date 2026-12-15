from __future__ import annotations

from typing import Any, Optional

from .module import register_data_report_routes
from .service import analyze_directory, build_report_pdf, list_template_meta, scan_directory


class DataReportService:
    """数据报告生成服务：扫描原始问卷数据、统计分析与四模板 PDF 生成。"""

    def list_templates(self) -> list[dict[str, Any]]:
        return list_template_meta()

    def scan_directory(self, path: str) -> dict[str, Any]:
        return scan_directory(path)

    def analyze_directory(
        self,
        path: str,
        template: str = "fumingchi",
        data_type: str = "auto",
        respondent_type: str = "大众",
    ) -> dict[str, Any]:
        return analyze_directory(path, template, data_type, respondent_type)

    def build_report(
        self,
        path: str,
        template: str,
        data_type: str,
        respondent_type: str,
        overrides: Optional[dict[str, Any]] = None,
    ) -> tuple[bytes, str]:
        analysis = analyze_directory(path, template, data_type, respondent_type)
        return build_report_pdf(analysis, template, overrides)


__all__ = ["DataReportService", "register_data_report_routes"]
