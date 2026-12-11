"""Live tutor and planner checks. Set MINUTE_STUDY_TEST_URL (through /api/v1) and MINUTE_STUDY_TEST_TOKEN for a test learner."""
import os
import re
from uuid import uuid4

import pytest
import requests


@pytest.fixture(scope="module")
def study():
    root = os.getenv("MINUTE_STUDY_TEST_URL")
    token = os.getenv("MINUTE_STUDY_TEST_TOKEN")
    if not root or not token:
        pytest.skip("A live test learner and API URL are required")
    client = requests.Session()
    client.headers["Authorization"] = "Bearer " + token

    def post(path, **data):
        response = client.post(root.rstrip("/") + "/study/youtube" + path, json=data, timeout=200)
        assert response.ok, (path, response.status_code, response.text[:180])
        return response.json()

    yield post
    client.close()


def test_formula_at_playhead_and_explicit_brief_request(study):
    lesson = study("",url="https://www.youtube.com/watch?v=tIeHLnjs5U8")["meeting_id"]
    def ask(question):
        result = study(f"/{lesson}/chat", question=question, language="en", seconds=172, request_id=str(uuid4()))
        answer = result["messages"][-1]
        assert any(c.get("kind")=="frame" and c["seconds"]==172 for c in answer["citations"])
        return answer["content"]
    explanation = ask("Giải thích các công thức hiện tại.")
    assert re.search(r"(?m)^#{1,4}\s",explanation) and "**" in explanation
    assert "$$" in explanation and re.search(r"\\(?:frac|partial|sigma)",explanation)
    brief = ask("Trong đúng một câu ngắn, ký hiệu y trên hình là gì?")
    assert len(brief.split())<65 and len(explanation.split())>3*len(brief.split())


def test_indirect_toeic_request_builds_grounded_course(study):
    nonce = str(uuid4())
    prompt = "Tôi muốn tìm hiểu lộ trình tự học TOEIC tại nhà (chi tiết từng level)."
    result = study("/planner", prompt=prompt, request_id=nonce, language="en")["result"]
    assert result["roadmap"] and len(result["stages"])>=2
    assert len(result["milestones"])>=2 and all(x["skill"] and x["pass_check"] for x in result["milestones"])
    assert "toeic" in result["title"].lower()
    sources = {source["playlist_id"] for source in result["sources"]}
    assert sources and all(re.fullmatch(r"PL[\w-]+", pid) for pid in sources)
    sessions = result["sessions"]
    assert len({s["stage"] for s in sessions if s["stage"]})>=2
    assert all(s["source_playlist"] in sources and s["exercise"] and s["check"] for s in sessions)
    assert study("/planner", prompt=prompt, request_id=nonce, language="en")["result"]==result


def test_only_one_clarification_for_missing_subject(study):
    nonce = str(uuid4())
    prompt = "Muốn học một thứ gì đó, lên lịch giúp mình."
    turn = study("/planner", prompt=prompt, request_id=nonce, language="vi")
    assert turn["kind"]=="clarification" and turn["question"].count("?")==1
    done = study("/planner", prompt=prompt, request_id=nonce, language="vi",
                 clarification_answer="Tự học vẽ phong cảnh bằng bút chì từ đầu. Một tuần, hai buổi.")
    assert len(done["result"]["sessions"])==2 and done["result"]["project_id"]
