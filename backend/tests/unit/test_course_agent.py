from app.services.course_agent import resolve
from app.api.v1.endpoints import youtube_lessons as api


def test_agent_schedules_all_pages_in_publisher_order(monkeypatch):
    prompt = "tôi muốn học khóa 3blue1brown series neural network"
    assert resolve(prompt) == "PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi"
    def page(pid, number):
        return {"title":"Neural networks","page": number, "has_more": number == 1, "videos": [{"video_id": str(number)}]}
    queued = []
    def enqueue(db, user, project, video, playlist):
        queued.append(video)
        return {"meeting_id": video}
    monkeypatch.setattr(api.youtube_service, "playlist_page", page)
    monkeypatch.setattr(api, "_import_video", enqueue)
    monkeypatch.setattr(api.course_workspace,"folder",lambda *args:"folder")
    from unittest.mock import Mock
    result = api.import_link(api.ImportRequest(url=prompt), "learner", Mock())
    assert result["prepared_count"] == 2
    assert queued == ["1", "2"]
