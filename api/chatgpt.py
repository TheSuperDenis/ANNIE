# api/chatgpt.py
import os, openai, backoff

openai.api_key = os.getenv("OPENAI_API_KEY")
from openai import RateLimitError, APIError

def query_chatgpt(prompt: str, model: str = "gpt-4o-mini",
                  retries: int = 3, fallback_model: str = "gpt-3.5-turbo") -> str:
    """
    Try the requested model; if we hit a quota / rate limit error,
    fall back to a cheaper model exactly once, then raise.
    """
    for attempt in range(retries):
        try:
            resp = openai.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            return resp.choices[0].message.content.strip()

        except RateLimitError as e:
            if model != fallback_model:           # first failure → try fallback
                model = fallback_model
                continue
            if attempt == retries - 1:            # all retries used
                raise
        except APIError as e:
            if attempt == retries - 1:
                raise