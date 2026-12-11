"""Server-side OpenAI inference for recorded lessons."""
import json
import os

import requests

from app.services.study_media import MediaError


def enabled():
    return bool(os.getenv("OPENAI_API_KEY"))


def _request(endpoint, **kwargs):
    if not enabled():
        raise MediaError("openai_unconfigured")
    try:
        response = requests.post("https://api.openai.com/v1/" + endpoint,
                                 headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
                                 timeout=(8, 65), **kwargs)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise MediaError("openai_unavailable") from exc


def chat(instructions, data, *, frame=None, tokens=1600):
    content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
    if frame:
        content.append({"type": "image_url", "image_url": {"url": frame, "detail": "auto"}})
    result = _request("chat/completions", json={
        "model": os.getenv("STUDY_CHAT_MODEL", "gpt-4o-mini"),
        "messages": [{"role": "system", "content": instructions},
                     {"role": "user", "content": content}],
        "response_format": {"type": "json_object"}, "temperature": 0.1, "max_tokens": tokens,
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
