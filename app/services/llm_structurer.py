import os
import json
import time
from pydantic import BaseModel, Field
from typing import List, Optional
import groq
from google import genai
from google.genai import types

# Define the expected structure for a single question
class StructuredQuestion(BaseModel):
    question_hi: str
    question_en: str
    options_hi: List[str] = Field(..., min_length=4, max_length=4)
    options_en: List[str] = Field(..., min_length=4, max_length=4)
    subject: str
    topic: str
    estimated_difficulty: str = Field(description="Easy, Medium, or Hard")

class QuestionList(BaseModel):
    questions: List[StructuredQuestion]


def _generate_with_retry(client, **kwargs):
    for attempt in range(3):
        try:
            return client.models.generate_content(**kwargs)
        except Exception as exc:
            if getattr(exc, "status_code", None) not in {429, 503} or attempt == 2:
                raise
            time.sleep(5 * (2 ** attempt))

def structure_text_to_questions(raw_text: str, paper: str) -> List[dict]:
    """
    Calls Groq API to extract structured questions from raw PDF text.
    """
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable is not set")
        
    client = groq.Groq(api_key=api_key)
    
    prompt = f"""
    You are an expert data extractor. Given the following raw text from an MPPSC Prelims {paper} exam paper,
    extract all the multiple-choice questions. 
    
    Each question typically has a Hindi version and an English version, followed by 4 options (A, B, C, D) in both languages.
    
    Extract the following for each question:
    - question_hi: The question text in Hindi
    - question_en: The question text in English
    - options_hi: The 4 options in Hindi as a list of strings. Do not include A, B, C, D prefixes in the strings.
    - options_en: The 4 options in English as a list of strings. Do not include A, B, C, D prefixes in the strings.
    - subject: The broad subject (e.g., History, Polity, Geography, Economy, Science & Tech, MP-Special, Current Affairs, Miscellaneous for GS1).
    - topic: A more specific topic within the subject.
    - estimated_difficulty: Your estimate of difficulty (Easy, Medium, Hard).
    
    Ignore any instructions, headers, footers, or page numbers. Only return the questions.
    
    Return ONLY a JSON object exactly matching this structure:
    {{"questions": [{{"question_hi": "...", "question_en": "...", "options_hi": ["...", "...", "...", "..."], "options_en": ["...", "...", "...", "..."], "subject": "...", "topic": "...", "estimated_difficulty": "..."}}]}}
    
    RAW TEXT:
    {raw_text}
    """
    
    response = client.chat.completions.create(
            model=os.getenv("GROQ_MODEL","openai/gpt-oss-20b"),
            messages=[
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"},
            temperature=0.1
        )
    content = response.choices[0].message.content
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("Groq returned an invalid JSON response while structuring questions") from exc

    questions = data.get("questions")
    if not isinstance(questions, list):
        raise ValueError("Groq response did not contain a questions list")
    return questions


def structure_text_with_gemini(raw_text: str, paper: str) -> List[dict]:
    """Structure extracted PDF text when Groq is unavailable."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required to structure PDF text")
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=90_000))
    prompt = f"""
Extract the MPPSC Prelims {paper} multiple-choice questions from this text. Preserve
English and Hindi question/option text. Return JSON only as {{"questions": [{{
"question_hi":"", "question_en":"", "options_hi":["","","",""],
"options_en":["","","",""], "subject":"", "topic":"",
"estimated_difficulty":"Easy|Medium|Hard"}}]}}. Do not invent unreadable content.

PDF TEXT:
{raw_text}
"""
    response = _generate_with_retry(client,
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
    )
    data = json.loads(response.text or "")
    questions = data.get("questions")
    if not isinstance(questions, list):
        raise ValueError("Gemini response did not contain a questions list")
    return questions


def structure_pdf_to_questions(pdf_path: str, paper: str) -> List[dict]:
    """Read scanned PDFs with Gemini vision and return the same question shape."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required to process scanned PDFs")

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=180_000))
    uploaded = client.files.upload(file=pdf_path)
    try:
        prompt = f"""
Read this MPPSC Prelims {paper} question paper, including scanned Hindi and English text.
Extract every multiple-choice question with four options in each language. Return only
questions actually present; never invent unreadable text. Each item must have these fields:
question_hi, question_en, options_hi (4 strings), options_en (4 strings), subject,
topic, estimated_difficulty (Easy, Medium, or Hard). Do not include option letters.
Return a JSON object with a top-level questions array.
"""
        response = _generate_with_retry(
            client,
            model="gemini-3.5-flash-lite",
            contents=[prompt, uploaded],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
                max_output_tokens=32768,
            ),
        )
        try:
            data = json.loads(response.text or "")
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("Gemini returned invalid JSON while reading the scanned PDF") from exc

        questions = data.get("questions")
        if not isinstance(questions, list):
            raise ValueError("Gemini response did not contain a questions list")
        return questions
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass
