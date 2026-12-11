"""Server-side OpenAI inference for recorded lessons."""
import json
import logging
import os
import time

import requests

from app.services.study_media import MediaError

logger = logging.getLogger(__name__)


def enabled():
    return bool(os.getenv("OPENAI_API_KEY"))


def _request(endpoint, **kwargs):
    if not enabled():
        raise MediaError("openai_unconfigured")
    for attempt in range(3):
        for _, stream, _ in kwargs.get("files", {}).values():
            stream.seek(0)
        try:
            response = requests.post("https://api.openai.com/v1/" + endpoint,
                                     headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
                                     timeout=(8, 65), **kwargs)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            logger.warning("Study inference %s attempt %d status %s (%s)", endpoint, attempt + 1, status, type(exc).__name__)
            if attempt == 2 or (status is not None and status < 500 and status not in (408, 429)):
                raise MediaError("openai_unavailable") from exc
            time.sleep(2 ** attempt)


def plan(instructions, data, *, tokens, schema=None):
    return chat(instructions,data,tokens=tokens,model=os.getenv("STUDY_PLANNER_MODEL", "gpt-5.4-mini"),schema=schema)


def chat(instructions, data, *, frame=None, tokens=1600, model=None, schema=None):
    content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
    model = model or os.getenv("STUDY_CHAT_MODEL", "gpt-4o-mini")
    if frame:
        model = os.getenv("STUDY_VISION_MODEL", "gpt-5.4-mini")
        content.append({"type": "image_url", "image_url": {"url": frame, "detail": "high"}})
    generation = ({"reasoning_effort": "low", "max_completion_tokens": tokens + 1000}
                  if model.startswith("gpt-5") else {"temperature": 0.1, "max_tokens": tokens})
    result = _request("chat/completions", json={
        "model": model,
        "messages": [{"role": "system", "content": instructions},
                     {"role": "user", "content": content}],
        "response_format": {"type":"json_schema","json_schema":schema} if schema else {"type":"json_object"}, **generation,
    })
    try:
        return json.loads(result["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MediaError("openai_unavailable") from exc


def transcribe(path):
    with path.open("rb") as audio:
        result = _request("audio/transcriptions", files={"file": (path.name, audio, "audio/wav")},
                          data={"model": os.getenv("STUDY_ASR_MODEL", "gpt-4o-mini-transcribe"),
                                "response_format": "json"})
    return (result.get("text") or "").strip()
