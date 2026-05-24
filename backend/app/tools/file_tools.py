from app.services.parser_service import build_upload_evidence, read_upload_text


async def parse_uploaded_file_tool(file, source_type: str, competitor: str, dimension: str, task_id: str) -> dict:
    text = await read_upload_text(file)
    evidence = build_upload_evidence(
        task_id=task_id,
        filename=file.filename or "upload",
        text=text,
        source_type=source_type,
        competitor=competitor,
        dimension=dimension,
    )
    return {
        "text_length": len(text),
        "evidence": evidence,
    }
