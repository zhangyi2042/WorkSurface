import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


logging.getLogger("pdfminer.pdffont").setLevel(logging.ERROR)
logging.getLogger("pdfminer").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


@dataclass
class TableData:
    headers: list[str]
    rows: list[list[str]]
    page: int = 0
    caption: str = ""


@dataclass
class ParsedPdfDocument:
    title: str = ""
    paragraphs: list[dict[str, Any]] = field(default_factory=list)
    tables: list[TableData] = field(default_factory=list)
    raw_text: str = ""


class PdfParser:
    def parse(self, file_path: str | Path) -> ParsedPdfDocument:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF 文件不存在: {path}")

        plumber_error: Exception | None = None
        try:
            return self._parse_with_pdfplumber(path)
        except Exception as exc:
            plumber_error = exc
            logger.warning("pdfplumber 解析失败 (%s)，尝试 PyMuPDF...", exc)

        try:
            return self._parse_with_pymupdf(path)
        except Exception as exc:
            raise RuntimeError(f"PDF 解析全部失败: pdfplumber={plumber_error}, pymupdf={exc}") from exc

    def _parse_with_pdfplumber(self, path: Path) -> ParsedPdfDocument:
        import pdfplumber

        document = ParsedPdfDocument()
        all_tables: list[TableData] = []

        with pdfplumber.open(path) as pdf:
            if pdf.metadata and pdf.metadata.get("Title"):
                document.title = str(pdf.metadata["Title"])

            for page_num, page in enumerate(pdf.pages, start=1):
                blocks = self._extract_pdfplumber_blocks(page)
                for block in blocks:
                    text = str(block.get("text", "")).strip()
                    if not text:
                        continue
                    document.paragraphs.append(
                        {
                            "text": text,
                            "page": page_num,
                            "type": self._classify_block(text),
                        }
                    )

                tables = self._extract_pdfplumber_tables(page)
                all_tables.extend(self._normalize_tables(tables, page_num))

        document.tables = all_tables
        document.raw_text = self._build_raw_text(document)
        return document

    def _parse_with_pymupdf(self, path: Path) -> ParsedPdfDocument:
        import fitz

        document = ParsedPdfDocument(title=path.stem)

        with fitz.open(str(path)) as pdf:
            for page_index in range(len(pdf)):
                page = pdf[page_index]
                text_dict = page.get_text("dict")

                for block in text_dict.get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    text = self._extract_fitz_block_text(block)
                    if text:
                        document.paragraphs.append(
                            {
                                "text": text,
                                "page": page_index + 1,
                                "type": "paragraph",
                            }
                        )

                try:
                    tables = page.find_tables()
                    for table in tables.tables:
                        df = table.to_pandas()
                        headers = [str(column).strip() for column in df.columns]
                        rows: list[list[str]] = []
                        for row in df.values.tolist():
                            clean_row = []
                            for cell in row:
                                if isinstance(cell, (list, tuple)):
                                    value = " ".join(str(item) for item in cell if item is not None)
                                elif cell is None:
                                    value = ""
                                else:
                                    value = str(cell)
                                clean_row.append(value.strip())
                            if any(clean_row):
                                rows.append(clean_row)
                        if headers or rows:
                            document.tables.append(TableData(headers=headers, rows=rows, page=page_index + 1))
                except Exception as exc:
                    logger.debug("PyMuPDF 表格提取失败: page=%s error=%s", page_index + 1, exc)

        document.raw_text = self._build_raw_text(document)
        return document

    def _extract_pdfplumber_blocks(self, page: Any) -> list[dict[str, Any]]:
        try:
            return page.extract_text_lines() or []
        except Exception:
            text = page.extract_text() or ""
            return [{"text": line} for line in text.splitlines() if line.strip()]

    def _extract_pdfplumber_tables(self, page: Any) -> list[list[list[Any]]]:
        try:
            return page.extract_tables(
                table_settings={"vertical_strategy": "lines", "horizontal_strategy": "lines"}
            ) or []
        except TypeError:
            return page.extract_tables() or []

    def _normalize_tables(self, tables: list[list[list[Any]]], page_num: int) -> list[TableData]:
        normalized: list[TableData] = []
        for table_data in tables:
            if not table_data:
                continue
            first_row = table_data[0] if table_data else []
            headers = [self._clean_cell(cell) for cell in first_row if self._clean_cell(cell)]
            rows: list[list[str]] = []
            for row in table_data[1:]:
                clean_row = [self._clean_cell(cell) for cell in row]
                if any(clean_row):
                    rows.append(clean_row)
            if headers or rows:
                normalized.append(TableData(headers=headers, rows=rows, page=page_num))
        return normalized

    def _build_raw_text(self, document: ParsedPdfDocument) -> str:
        parts = [paragraph["text"] for paragraph in document.paragraphs if paragraph.get("text")]
        for table in document.tables:
            if table.headers:
                parts.append("\t".join(table.headers))
            for row in table.rows:
                parts.append("\t".join(str(cell) for cell in row if cell is not None))
        return "\n".join(part for part in parts if part).strip()

    def _extract_fitz_block_text(self, block: dict[str, Any]) -> str:
        texts: list[str] = []
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = str(span.get("text", ""))
                if text:
                    texts.append(text)
        return "".join(texts).strip()

    def _classify_block(self, text: str) -> str:
        if len(text) < 10:
            return "heading"
        words = text.split()
        if all(word.isupper() for word in words if word.isalpha()) and len(words) <= 8:
            return "heading"
        return "paragraph"

    def _clean_cell(self, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()
