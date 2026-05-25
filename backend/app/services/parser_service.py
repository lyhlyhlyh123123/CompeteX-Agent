import csv
import hashlib
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO

from docx import Document
from openpyxl import load_workbook


def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


async def read_upload_text(file) -> str:
    content = await file.read()
    filename = file.filename or "upload"
    lower = filename.lower()
    if lower.endswith(".docx"):
        document = Document(BytesIO(content))
        return "\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())
    if lower.endswith(".xlsx"):
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        rows = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                values = [str(value) for value in row if value is not None]
                if values:
                    rows.append(" | ".join(values))
        return "\n".join(rows)
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("gb18030", errors="ignore")


def summarize_csv(text: str) -> tuple[int, str]:
    reader = csv.reader(StringIO(text))
    rows = list(reader)
    if not rows:
        return 0, "上传的问卷文件为空。"
    header = rows[0]
    samples = rows[1:]
    sample_size = len(samples)
    preview = "；".join(" / ".join(cell for cell in row[:4] if cell) for row in samples[:5])
    return sample_size, f"共解析 {sample_size} 份问卷样本。字段：{', '.join(header[:8])}。样本摘要：{preview}"


def build_upload_evidence(
    task_id: str,
    filename: str,
    text: str,
    source_type: str,
    competitor: str,
    dimension: str,
) -> dict:
    if source_type == "survey_result":
        sample_size, snippet = summarize_csv(text)
        title = f"问卷结果：{filename}"
        credibility = "A" if sample_size else "B"
    elif source_type == "user_interview":
        snippet = f"访谈记录摘要：{text[:800]}"
        title = f"访谈记录：{filename}"
        credibility = "A"
    else:
        snippet = f"补充资料摘要：{text[:800]}"
        title = f"补充资料：{filename}"
        credibility = "B"

    prefix = "survey_result" if source_type == "survey_result" else "interview" if source_type == "user_interview" else "upload"
    digest = hashlib.sha256((filename + text[:500]).encode("utf-8")).hexdigest()[:8]
    return {
        "source_id": f"{prefix}_{digest}",
        "task_id": task_id,
        "competitor": competitor,
        "dimension": dimension,
        "source_type": source_type,
        "url": "",
        "file_name": filename,
        "title": title,
        "publisher": "user_upload",
        "access_time": now_iso(),
        "content_snippet": snippet,
        "raw_text": text,
        "raw_text_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "credibility": credibility,
        "collection_method": "uploaded_file",
        "robots_allowed": True,
        "requires_login": False,
    }
