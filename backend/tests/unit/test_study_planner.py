from app.services import course_agent
from app.services.lesson_chat import _thread, needs_frame
from app.services.study_planner import explicit_playlist, clips_for
from app.services.study_planner import Brief, requested_count


def test_prompt_picks_exact_stanford_edition_and_markdown_url():
    pid = "PL3FW7Lu3i5JvHM8ljYj-zLfQRF3EO8sYv"
    assert course_agent.resolve("Stanford CS231n Spring 2017") == pid
    assert explicit_playlist(f"Soạn giáo án từ [playlist](https://www.youtube.com/playlist?list={pid}).") == pid
    assert explicit_playlist("Soạn giáo án Stanford CS231n Xuân 2017 trong 4 tuần") == pid


def test_verified_clips_fit_budget_and_use_source_boundaries():
    cues = [(i*12+.2, i*12+11.8, f"passage {i}") for i in range(80)]
    clips = clips_for(cues, 10)
    assert len(clips) == 6
    for c in clips:
        assert c["start"] in {r[0] for r in cues} and c["end"] in {r[1] for r in cues}
        assert 0 < c["end"] - c["start"] < 600
    assert clips_for([], 60) == []
    assert clips_for([(5, 2000, "long passage")], 5) == []


def test_chat_follows_the_session_and_is_private_to_its_learner():
    thread = _thread("lecture", "learner", "slot")
    assert thread == _thread("new-lecture", "learner", "slot")
    assert thread != _thread("lecture", "learner", "another-slot")
    assert thread != _thread("lecture", "someone-else", "slot")
    assert thread != _thread("lecture", "learner")


def test_spoken_total_is_distinct_from_frequency_or_addition():
    brief = Brief(course="",weeks=4,per_week=2,minutes=45,total_sessions=8)
    assert requested_count("đúng hai buổi trong một tuần",brief)==2
    assert requested_count("chỉ hai buổi mỗi tuần",brief)==8
    assert requested_count("thêm đúng hai buổi",brief)==8


def test_slide_question_needs_frame_but_model_question_can_use_transcript():
    assert needs_frame("Giải thích figure trong slide")
    assert needs_frame("Biểu đồ này nói gì?")
    assert needs_frame("giải thích các công thức hiện tại")
    assert needs_frame("What does this equation mean?")
    assert needs_frame("Ký hiệu ở dòng này có nghĩa gì?")
    assert not needs_frame("Giải thích mô hình CNN")
