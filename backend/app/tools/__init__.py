from app.tools.file_tools import parse_uploaded_file_tool
from app.tools.registry import registry


registry.register(
    "parse_uploaded_file",
    "解析用户上传的 CSV/XLSX/TXT/DOCX，并返回可进入 Analysis Integration 的结构化 evidence 草案。",
    parse_uploaded_file_tool,
)
