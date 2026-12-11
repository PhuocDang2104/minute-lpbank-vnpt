from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import lesson_chat, study_media


def test_tutor_composes_a_teaching_answer_but_honors_explicit_length():
    assert lesson_chat.reply_style("Giải thích từng bước giúp mình")== "teaching"
    assert lesson_chat.reply_style("Trả lời trong đúng một câu")== "requested"
    assert lesson_chat.reply_style("Just the answer, please")== "requested"
    assert lesson_chat.teaching_answer({"answer":"too short"}) is None
    text = lesson_chat.teaching_answer({"key_idea":"Takeaway", "sections":[
        {"heading":"Symbols","body":"The input is $x$."},{"heading":"Calculation","body":"$$x^2$$"}]})
    assert text.startswith("**Takeaway**") and text.count("### ")==2 and "$$x^2$$" in text


@pytest.mark.parametrize(("header", "expected"), [(None, (0, 99)), ("bytes=4-11", (4, 11)),
                        ("bytes=-5", (95, 99)), ("bytes=80-", (80, 99)), ("bytes=99-200", (99, 99))])
def test_browser_ranges(header, expected):
    assert study_media.byte_range(header, 100) == expected


@pytest.mark.parametrize("header", ["bytes=100-", "bytes=5-2", "bytes=0-1,3-4", "bytes=-", "bytes=-0"])
def test_invalid_range(header):
    with pytest.raises(HTTPException) as err:
        study_media.byte_range(header, 100)
    assert err.value.status_code == 416


def test_playhead_survives_retrieval_on_long_video(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unit-test")
    chunks = [SimpleNamespace(chunk_index=i, start_time=i*10, end_time=(i+1)*10, text="irrelevant " * 18)
              for i in range(300)]
    evidence = lesson_chat._evidence(chunks, "Explain the slide", [], None, seconds=1775)
    assert chunks[177] in evidence
    assert all(175 <= c.chunk_index <= 178 for c in evidence)


def test_private_playback_signature_is_bound_to_learner_and_recording():
    original = study_media.ticket("lesson", "recording", "learner1", 42)
    assert original != study_media.ticket("lesson", "recording", "learner2", 42)
    assert original != study_media.ticket("lesson", "replacement", "learner1", 42)
