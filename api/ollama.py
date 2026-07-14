# api/ollama.py
import requests
import os
import json

OLLAMA_API_URL = os.getenv("OLLAMA_API_URL", "http://localhost:11434/api/generate")

def query_ollama(prompt, model="llama3"):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False
    }
    try:
        response = requests.post(OLLAMA_API_URL, json=payload)
        response.raise_for_status()
        return response.json().get("response", "")
    except Exception as e:
        return f"[Error querying Ollama]: {e}"

# Usage:
# from api.ollama import query_ollama
# output = query_ollama("Who are you?")

def stream_ollama(prompt: str, model: str = "llama3"):
    """
    Yield each JSON line from /api/generate with stream=True.
    Returns dicts like {"response": "Hel", "done": false, ...}.
    """
    body = {"model": model, "prompt": prompt, "stream": True}
    with requests.post(OLLAMA_API_URL, json=body, stream=True, timeout=300) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            yield json.loads(line.decode("utf-8", errors="ignore"))
# ────────────────────────────────────────────────────────────────