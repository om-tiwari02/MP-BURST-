import pdfplumber

def extract_text_chunks_from_pdf(pdf_path: str, chunk_size_pages: int = 5) -> list[str]:
    """
    Extracts text from a given PDF file and groups it into chunks of pages.
    This helps avoid LLM output token limits.
    """
    if chunk_size_pages < 1:
        raise ValueError("chunk_size_pages must be at least 1")

    chunks = []
    pages_with_text = 0
    pages_without_text = 0
    current_chunk = ""
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text() or ""
            if text:
                current_chunk += text + "\n\n"
                pages_with_text += 1
            else:
                pages_without_text += 1
            
            if (i + 1) % chunk_size_pages == 0:
                if current_chunk.strip():
                    chunks.append(current_chunk)
                current_chunk = ""
        
        if current_chunk.strip():
            chunks.append(current_chunk)

    page_count = pages_with_text + pages_without_text
    if pages_with_text == 0:
        raise ValueError(
            f"{pdf_path} contains no machine-readable text ({pages_without_text} pages). "
            "This PDF appears to be scanned and needs OCR before ingestion."
        )
    if page_count and pages_without_text / page_count > 0.2:
        raise ValueError(
            f"{pdf_path} has no extractable text on {pages_without_text} of {page_count} pages. "
            "Use the PDF vision fallback to include its scanned pages."
        )

    if page_count and sum(len(chunk) for chunk in chunks) < page_count * 100:
        raise ValueError(
            f"{pdf_path} produced too little text for {page_count} pages; the PDF is likely scanned. "
            "Use the PDF vision fallback to read the page images."
        )

    # pdfplumber can return garbled text for PDFs with custom embedded fonts. A simple
    # symbol ratio catches the worst cases and prevents sending unusable text to the LLM.
    text = "\n".join(chunks)
    visible = [char for char in text if not char.isspace()]
    suspicious = sum(not (char.isalnum() or char in ".,;:!?()[]{}'\"-_/+%#&@=<>|\\") for char in visible)
    if visible and suspicious / len(visible) > 0.35:
        raise ValueError(
            f"{pdf_path} yielded mostly non-text symbols; its embedded font encoding "
            "cannot be read reliably. Use OCR or a text-based copy of the PDF."
        )
            
    return chunks
