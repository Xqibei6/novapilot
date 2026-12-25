from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pymupdf
import pandas as pd
import xlrd
from docx import Document as DocxDocument

from app.core.exceptions import AppError

SUPPORTED_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".html",
    ".css",
    ".xml",
    ".yaml",
    ".yml",
    ".log",
    ".sql",
    ".ini",
    ".toml",
}
SUPPORTED_EXTENSIONS = SUPPORTED_TEXT_EXTENSIONS | {".pdf", ".docx", ".csv", ".xlsx", ".xls", ".json"}


def _read_text_with_fallback(file_path: Path) -> str:
    raw = file_path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_document(file_path: Path) -> str:
    """Parse supported document formats into clean UTF-8 text."""
    ext = file_path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise AppError(
            f"不支持的文件格式 '{ext}'，当前支持：{', '.join(sorted(SUPPORTED_EXTENSIONS))}",
            status_code=400,
            code="UNSUPPORTED_FILE_TYPE",
        )

    try:
        if ext in SUPPORTED_TEXT_EXTENSIONS:
            return _read_text_with_fallback(file_path)

        if ext == ".json":
            text = _read_text_with_fallback(file_path)
            try:
                parsed = json.loads(text)
                return json.dumps(parsed, ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                return text

        if ext == ".pdf":
            pages: list[str] = []
            with pymupdf.open(str(file_path)) as doc:
                for idx, page in enumerate(doc, start=1):
                    content = (page.get_text("text") or "").strip()
                    if content:
                        pages.append(f"[第 {idx} 页]\n{content}")
            return "\n\n".join(pages)

        if ext == ".docx":
            doc = DocxDocument(str(file_path))
            parts: list[str] = []
            for p in doc.paragraphs:
                if p.text.strip():
                    parts.append(p.text.strip())
            for table in doc.tables:
                rows_text = []
                for row in table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    rows_text.append(" | ".join(cells))
                if rows_text:
                    parts.append("\n".join(rows_text))
            return "\n\n".join(parts)

        if ext == ".csv":
            df = pd.read_csv(StringIO(_read_text_with_fallback(file_path)))
            header = f"CSV 数据表（共 {len(df)} 行，{len(df.columns)} 列）\n列名：{', '.join(map(str, df.columns))}\n\n"
            return header + df.to_csv(index=False)

        if ext == ".xls":
            # xlrd reads older BIFF streams that pandas cannot always auto-detect.
            def cell_value(cell):
                if cell.ctype == xlrd.XL_CELL_DATE:
                    return xlrd.xldate_as_datetime(cell.value, book.datemode).isoformat(sep=" ")
                if cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    return bool(cell.value)
                return cell.value

            sheets_out = []
            with xlrd.open_workbook(str(file_path), on_demand=True) as book:
                for sheet in book.sheets():
                    rows = ([cell_value(cell) for cell in sheet.row(i)] for i in range(sheet.nrows))
                    columns = next(rows, [])
                    df = pd.DataFrame(rows, columns=columns)
                    sheets_out.append(f"[Sheet: {sheet.name}]（{len(df)} 行 × {len(columns)} 列）\n" + df.to_csv(index=False))
            return "\n\n".join(sheets_out)

        if ext == ".xlsx":
            sheets_out: list[str] = []
            with pd.ExcelFile(file_path, engine="openpyxl") as excel:
                for sheet_name in excel.sheet_names:
                    df = pd.read_excel(excel, sheet_name=sheet_name)
                    header = f"[Sheet: {sheet_name}]（{len(df)} 行 × {len(df.columns)} 列）\n列名：{', '.join(map(str, df.columns))}\n"
                    sheets_out.append(header + df.to_csv(index=False))
            return "\n\n".join(sheets_out)

    except AppError:
        raise
    except Exception as exc:
        raise AppError(f"解析文件 '{file_path.name}' 失败：{exc}", status_code=400, code="PARSE_ERROR") from exc

    return ""


def split_text(
    text: str,
    chunk_size: int = 400,
    chunk_overlap: int = 60,
) -> list[str]:
    """Chinese-friendly recursive character text splitter with overlap."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    chunk_overlap = max(0, min(chunk_overlap, chunk_size // 2))

    separators = ["\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; ", "，", ", ", " ", ""]

    def _split_recursive(segment: str, sep_idx: int) -> list[str]:
        if len(segment) <= chunk_size or sep_idx >= len(separators):
            return [segment]

        sep = separators[sep_idx]
        if sep == "":
            # Apply overlap only once, when packing the atoms below.
            return [segment[i : i + chunk_size] for i in range(0, len(segment), chunk_size)]

        if sep not in segment:
            return _split_recursive(segment, sep_idx + 1)

        raw_parts = segment.split(sep)
        pieces: list[str] = []
        for idx, part in enumerate(raw_parts):
            piece = part + sep if idx < len(raw_parts) - 1 else part
            if not piece:
                continue
            if len(piece) > chunk_size:
                pieces.extend(_split_recursive(piece, sep_idx + 1))
            else:
                pieces.append(piece)
        return pieces

    atoms = _split_recursive(cleaned, 0)
    chunks: list[str] = []
    current = ""

    for atom in atoms:
        if len(current) > chunk_overlap and len(current) + len(atom) > chunk_size:
            if current.strip():
                chunks.append(current.strip())
            current = current[-chunk_overlap:] if chunk_overlap else ""
        current += atom
        while len(current) > chunk_size:
            piece = current[:chunk_size].strip()
            if piece:
                chunks.append(piece)
            current = current[chunk_size - chunk_overlap:]

    if current.strip():
        chunks.append(current.strip())

    return chunks
