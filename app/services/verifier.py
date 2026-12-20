import os
from typing import Tuple
from google import genai
from google.genai import types
from groq import Groq
import json

def call_gemini(prompt: str) -> str:
    """Calls Gemini API for verification"""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required for verification")
        
    client = genai.Client(api_key=api_key)
    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.1)
        )
        return response.text.strip().upper()
    except Exception as e:
        print(f"Gemini error: {e}")
        return ""

def call_groq(prompt: str) -> str:
    """Calls Groq API for verification"""
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is required for verification")
        
    # We will use llama3-8b-8192 or mixtral for Groq
    client = Groq(api_key=api_key)
    try:
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="llama-3.1-8b-instant",
            temperature=0.1,
            max_tokens=10
        )
        return chat_completion.choices[0].message.content.strip().upper()
    except Exception as e:
        print(f"Groq error: {e}")
        return ""

def generate_prompts(question: str, options: list[str]) -> Tuple[str, str]:
    """Generates two prompt variants for verification"""
    # Direct answer prompt
    prompt1 = f"""
    You are an expert on MPPSC and general knowledge.
    Question: {question}
    Options:
    A) {options[0] if len(options) > 0 else ''}
    B) {options[1] if len(options) > 1 else ''}
    C) {options[2] if len(options) > 2 else ''}
    D) {options[3] if len(options) > 3 else ''}
    
    Which option is correct? Provide ONLY the letter (A, B, C, or D).
    """
    
    # Elimination reasoning prompt
    prompt2 = f"""
    Read the following question and options carefully.
    Question: {question}
    A) {options[0] if len(options) > 0 else ''}
    B) {options[1] if len(options) > 1 else ''}
    C) {options[2] if len(options) > 2 else ''}
    D) {options[3] if len(options) > 3 else ''}
    
    Think step by step and eliminate incorrect options. Finally, state the correct option letter.
    Your last character must be the correct option letter (A, B, C, or D).
    """
    return prompt1, prompt2

def parse_answer(response: str) -> str:
    """Extracts the final option character (A, B, C, D) from response"""
    if not response:
        return ""
        
    for char in reversed(response):
        if char in ['A', 'B', 'C', 'D']:
            return char
            
    return ""

def verify_question_answer(question_en: str, options_en: list[str]) -> Tuple[str, str]:
    """
    Runs an ensemble verification over Gemini and Groq (4 votes total).
    Returns (predicted_answer, confidence).
    """
    prompt1, prompt2 = generate_prompts(question_en, options_en)
    
    votes = []
    
    # Vote 1 & 2: Gemini
    if os.getenv("GEMINI_API_KEY"):
        res1 = call_gemini(prompt1)
        res2 = call_gemini(prompt2)
        votes.append(parse_answer(res1))
        votes.append(parse_answer(res2))
        
    # Vote 3 & 4: Groq
    if os.getenv("GROQ_API_KEY"):
        res3 = call_groq(prompt1)
        res4 = call_groq(prompt2)
        votes.append(parse_answer(res3))
        votes.append(parse_answer(res4))
        
    votes = [v for v in votes if v in ['A', 'B', 'C', 'D']]
    
    if not votes:
        return "", "low"
        
    # Count occurrences
    counts = {}
    for v in votes:
        counts[v] = counts.get(v, 0) + 1
        
    best_ans = max(counts, key=counts.get)
    max_count = counts[best_ans]
    total_votes = len(votes)
    
    # Calculate confidence based on PRD
    if max_count == 4:
        confidence = "high"
    elif max_count == 3:
        confidence = "medium"
    else:
        confidence = "low"
        
    return best_ans, confidence
