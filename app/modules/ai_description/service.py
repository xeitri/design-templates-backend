"""
AI Description module — send a preview image to local Ollama (Gemma 3 12B)
and receive a structured JSON description.

This module does NOT save anything to the database.
It only returns the JSON dict to the caller.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import httpx
from loguru import logger
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings

# ─────────────────────────────────────────────────────────────────────────────
# Prompt
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are a professional design template analyst.
Your task is to analyze a design template image and return a structured JSON description.
Respond ONLY with valid JSON, no extra text.

JSON schema:
{
  "title": "short descriptive title (5-10 words)",
  "description": "1-3 sentence description of the template",
  "style": "design style keywords (e.g. modern, minimalist, corporate)",
  "colors": ["primary color", "secondary color", ...],
  "elements": ["chart", "icon", "text block", ...],
  "use_cases": ["business presentation", "social media post", ...],
  "target_audience": "who would use this template",
  "keywords": ["keyword1", "keyword2", ...],
  "complexity": "simple | medium | complex",
  "format": "detected format or 'unknown'"
}"""

USER_PROMPT = "Analyze this design template and return the JSON description."


# ─────────────────────────────────────────────────────────────────────────────
# Service
# ─────────────────────────────────────────────────────────────────────────────


@retry(
    retry=retry_if_exception_type((httpx.HTTPError, ValueError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
)
async def describe_image(image_path: str | Path) -> dict:
    """
    Send a preview image to Ollama Gemma 3 12B and return a JSON description.

    Args:
        image_path: Absolute or relative (to storage/) path to the preview image.

    Returns:
        dict matching the JSON schema above.
    """
    abs_path = Path(image_path)
    if not abs_path.is_absolute():
        abs_path = settings.STORAGE_PATH / image_path

    if not abs_path.exists():
        raise FileNotFoundError(f"Preview image not found: {abs_path}")

    # Encode image to base64
    with open(abs_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode("utf-8")

    payload = {
        "model": settings.OLLAMA_MODEL,
        "system": SYSTEM_PROMPT,
        "prompt": USER_PROMPT,
        "images": [image_b64],
        "stream": False,
        "options": {
            "temperature": 0.2,
            "top_p": 0.9,
        },
    }

    logger.debug(f"AI: sending {abs_path.name} to Ollama ({settings.OLLAMA_MODEL})")

    async with httpx.AsyncClient(timeout=settings.OLLAMA_TIMEOUT) as client:
        resp = await client.post(
            f"{settings.OLLAMA_BASE_URL}/api/generate",
            json=payload,
        )
        resp.raise_for_status()
        raw = resp.json().get("response", "")

    return _parse_json_response(raw)


def _parse_json_response(raw: str) -> dict:
    """Extract JSON from model response (may include markdown fences)."""
    # Strip markdown code fences if present
    match = re.search(r"```(?:json)?\s*([\s\S]+?)```", raw)
    if match:
        raw = match.group(1)

    # Try direct parse
    try:
        data = json.loads(raw.strip())
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    # Try to find first {...} block
    match = re.search(r"\{[\s\S]+\}", raw)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    logger.warning(f"AI: failed to parse JSON response: {raw[:200]}")
    raise ValueError(f"Could not parse JSON from model response: {raw[:200]}")
