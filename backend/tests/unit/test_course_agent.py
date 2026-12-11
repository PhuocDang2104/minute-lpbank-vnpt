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


def test_discovery_only_uses_ids_from_youtube(monkeypatch):
    from app.services import course_agent
    monkeypatch.setattr(course_agent, "search_playlists", lambda q: [{"playlist_id":q,"title":q,"channel":"school"}])
    monkeypatch.setattr(course_agent.study_ai, "chat", lambda *args,**kw: {"playlist_ids":["made-up","reading","reading","listening"]})
    found = course_agent.discover("TOEIC at home", ["reading","listening"])
    assert [source["playlist_id"] for source in found] == ["reading","listening"]


def test_draft_retries_invalid_source_before_saving(monkeypatch):
    from app.services import study_planner
    seen = []
    def respond(instructions, inputs, **kw):
        seen.append(inputs)
        return {"sessions":[{"video":"actual" if len(seen)>1 else "invented","objective":"a","exercise":"b","check":"c"}]}
    monkeypatch.setattr(study_planner.study_ai,"chat",respond)
    assert study_planner.draft_batch("plan",{},1,{"actual":{}})[0].video=="actual"
    assert "correction" in seen[1]
