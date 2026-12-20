import json
import os
import re

from google import genai
from google.genai import types


def explain_question_from_web(question) -> dict:
    """Use Gemini Search grounding to verify an answer and explain it bilingually."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    prompt = f"""
Use Google Search to verify this MPPSC {question.year} {question.paper.value} question at exam time.
Options in order are A, B, C, D. Write original explanations in English and Devanagari Hindi. Prefer official,
primary sources and reputable reference sources. Return JSON only, with:
answer (A/B/C/D), explanation_en, explanation_hi. If the question is ambiguous or
cannot be verified, set answer to an empty string and explain the uncertainty.

Question in English: {question.question_en}
Question in Hindi: {question.question_hi}
Options in English: {json.dumps(question.options_en, ensure_ascii=False)}
Options in Hindi: {json.dumps(question.options_hi, ensure_ascii=False)}
"""
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=90_000))
    response = client.models.generate_content(
        model=os.getenv("SEARCH_MODEL", "gemini-3.8-flash"),
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.1,
        ),
    )
    raw = (response.text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    result = json.loads(raw)
    answer = str(result.get("answer", "")).strip().upper()
    if answer not in {"A", "B", "C", "D"}:
        answer = ""

    sources = []
    for candidate in response.candidates or []:
        metadata = getattr(candidate, "grounding_metadata", None)
        for chunk in getattr(metadata, "grounding_chunks", []) or []:
            web = getattr(chunk, "web", None)
            uri = getattr(web, "uri", None)
            title = getattr(web, "title", None)
            if uri and uri.startswith("https://") and uri not in {source["url"] for source in sources}:
                sources.append({"title": title or uri, "url": uri})

    return {
        "answer": answer,
        "explanation_en": str(result.get("explanation_en", "")),
        "explanation_hi": str(result.get("explanation_hi", "")),
        "sources": sources,
        "confidence": "medium" if answer and sources else "low",
    }
