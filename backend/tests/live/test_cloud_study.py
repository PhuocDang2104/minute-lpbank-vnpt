"""Opt-in paid cloud acceptance test. Use a dedicated learner and set
MINUTE_STUDY_API (ending in /api/v1) and MINUTE_STUDY_TOKEN to run.
The test creates or reopens two private lessons and stores two tutor turns.
"""
import os
import time
from uuid import uuid4

import pytest
import requests

API = os.getenv("MINUTE_STUDY_API")
TOKEN = os.getenv("MINUTE_STUDY_TOKEN")
pytestmark = pytest.mark.skipif(not API or not TOKEN, reason="requires a configured live study deployment")


@pytest.mark.parametrize("video,seconds,visual", [("2fq9wYslV0A", 1220, False), ("HOfdboHvshg", 21, True)])
def test_cloud_lesson(video, seconds, visual):
    with requests.Session() as client:
        client.headers["Authorization"] = "Bearer " + TOKEN

        def request(method, route, **kwargs):
            response = client.request(method, API.rstrip("/") + "/study/youtube" + route, timeout=90, **kwargs)
            response.raise_for_status()
            return response.json()

        opened = request("POST", "", json={"url": "https://youtu.be/" + video})
        lesson = "/" + opened["meeting_id"]
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            state = request("GET", lesson)
            if state["status"] in ("failed", "ready"):
                break
            time.sleep(1)
        assert state["status"] == "ready", state["error_code"]
        cues = request("GET", lesson + "/transcript")
        assert cues
        cue = min(cues, key=lambda c: abs(c["start"] - seconds))
        window = {"start": cue["index"], "language": "vi"}
        translations = request("POST", lesson + "/translations", json=window)
        assert any(t["index"] == cue["index"] and t["translation"] for t in translations)
        assert request("POST", lesson + "/translations", json=window) == translations
        if visual:
            assert state["source"] == "openai_asr" and state["playback_query"]
            url = API.rstrip("/") + "/study/youtube" + lesson + "/recording?" + state["playback_query"]
            with requests.get(url, headers={"Range": "bytes=0-31"}, timeout=10) as media:
                assert media.status_code == 206 and b"ftyp" in media.content and len(media.content) == 32
            with requests.get(url.split("&sig=")[0] + "&sig=" + "0" * 64, timeout=10) as denied:
                assert denied.status_code == 403
        question = "Mô tả khung hình đang xem." if visual else "Giảng viên đang giải thích gì ở đoạn này?"
        payload = {"seconds": seconds, "question": question, "language": "vi", "request_id": str(uuid4())}
        messages = request("POST", lesson + "/chat", json=payload)["messages"]
        assert request("POST", lesson + "/chat", json=payload)["messages"] == messages
        refs = messages[-1]["citations"]
        if visual:
            assert any(r.get("kind") == "frame" and r["seconds"] == seconds for r in refs)
        else:
            assert any(abs(r["seconds"] - seconds) < 40 for r in refs)
