from types import SimpleNamespace

import pytest

from app.services import youtube_service as yt


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=2fq9wYslV0A&t=100", "youtu.be/2fq9wYslV0A",
    "https://m.youtube.com/shorts/2fq9wYslV0A", "https://www.youtube-nocookie.com/embed/2fq9wYslV0A",
])
def test_video_link(url):
    assert yt.parse_link(url) == ("2fq9wYslV0A", None)


@pytest.mark.parametrize("url", ["https://other.example/watch?v=2fq9wYslV0A", "https://youtube.com/channel/x",
                                 "https://youtube.com@other.example/watch?v=2fq9wYslV0A", "youtu.be/too-short"])
def test_rejects_non_video(url):
    with pytest.raises(ValueError):
        yt.parse_link(url)


def test_playlist_context():
    assert yt.parse_link("youtube.com/playlist?list=PLabc") == (None, "PLabc")
    assert yt.parse_link("youtube.com/watch?v=2fq9wYslV0A&list=PLabc") == ("2fq9wYslV0A", "PLabc")


def test_cloud_frame_uses_requested_second_and_public_stream(monkeypatch):
    monkeypatch.setattr(yt, "_yt_dlp", lambda *args: "https://r1.googlevideo.com/videoplayback")
    monkeypatch.setattr(yt.study_media, "read_frame", lambda url,seconds,protocols: (url,seconds,protocols))
    yt._public_video_stream.cache_clear()
    assert yt.public_frame_at("DAOcjicFr1Y",928) == ("https://r1.googlevideo.com/videoplayback",928,"https,tls,tcp")
    yt._public_video_stream.cache_clear()
    monkeypatch.setattr(yt, "_yt_dlp", lambda *args: "https://example.org/video")
    assert yt.public_frame_at("DAOcjicFr1Y",928) is None


def test_paragraphs_preserve_words_and_gaps():
    cues = yt.paragraphs([yt.Cue(1, 3, "A &amp; B"), yt.Cue(3, 5, "go together."),
                          yt.Cue(10, 11, "\nSecond paragraph.")])
    assert cues == [yt.Cue(1, 5, "A & B go together."), yt.Cue(10, 11, "Second paragraph.")]


def test_manual_caption_preferred(monkeypatch):
    def track(auto, language, value):
        return SimpleNamespace(is_generated=auto, language_code=language,
                               fetch=lambda: [SimpleNamespace(start=2, duration=3, text=value)])
    tracks = [track(True, "vi", "automatic"), track(False, "en-US", "original")]
    monkeypatch.setattr(yt, "YouTubeTranscriptApi", lambda **_: SimpleNamespace(list=lambda _: tracks))
    assert yt.captions("2fq9wYslV0A") == ([yt.Cue(2, 5, "original")], "en-US", "captions")
