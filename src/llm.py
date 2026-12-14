import os
import re
from typing import Optional

from groq import Groq

from src.github_auth import _load_env

# Groq retired mixtral-8x7b-32768; override with GROQ_MODEL in .env if needed.
DEFAULT_MODEL = "llama-3.3-70b-versatile"


def _setting(name: str) -> Optional[str]:
    return os.getenv(name) or _load_env().get(name)


def get_client() -> Groq:
    api_key = _setting("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY not set. Get a free key at https://console.groq.com/keys "
            "and add a line GROQ_API_KEY=... to the .env file."
        )
    # Retries cover Groq's free-tier rate limits (HTTP 429).
    return Groq(api_key=api_key, max_retries=5)


def get_model() -> str:
    return _setting("GROQ_MODEL") or DEFAULT_MODEL


def strip_code_fence(text: str) -> str:
    """Remove a ```markdown ... ``` wrapper the model sometimes adds."""
    text = text.strip()
    match = re.fullmatch(r"```[a-zA-Z]*\n(.*)\n```", text, flags=re.DOTALL)
    return match.group(1).strip() if match else text


def chat(system: str, user: str, max_tokens: int = 2048, temperature: float = 0.3) -> str:
    response = get_client().chat.completions.create(
        model=get_model(),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return strip_code_fence(response.choices[0].message.content or "")
