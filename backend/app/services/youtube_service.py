"""Public YouTube sources, original caption tracks and incremental Whisper transcription."""
import asyncio
import html
import json
import math
import re
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    AgeRestricted, NoTranscriptFound, TranscriptsDisabled, VideoUnavailable, VideoUnplayable,
)

from app.services.asr_service import transcribe_audio_file
from app.services.video_inference_service import _extract_whisper_segments

VIDEO_ID = re.compile(r"^[\w-]{11}$", re.ASCII)
LIST_ID = re.compile(r"^[\w-]{2,100}$", re.ASCII)
PAGE_SIZE = 50


class MediaError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass
class Cue:
    start: float
    end: float
    text: str


def parse_link(value: str) -> tuple[str | None, str | None]:
    value = value.strip()
    url = urlsplit(value if "://" in value else "https://" + value)
    host = url.hostname
    if url.scheme not in ("http", "https") or url.username or url.password or url.port:
        raise ValueError("invalid_youtube_link")
    query = parse_qs(url.query)
    playlist = query.get("list", [None])[0]
    path = url.path.strip("/").split("/")
    video = None
    if host in ("youtu.be", "www.youtu.be") and len(path) == 1:
        video = path[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                  "youtube-nocookie.com", "www.youtube-nocookie.com"):
        if path == ["watch"]:
            video = query.get("v", [None])[0]
        elif len(path) == 2 and path[0] in ("embed", "shorts", "live", "v"):
            video = path[1]
        elif path != ["playlist"]:
            raise ValueError("invalid_youtube_link")
    else:
        raise ValueError("invalid_youtube_link")
    if (video is not None and not VIDEO_ID.fullmatch(video)) or (playlist and not LIST_ID.fullmatch(playlist)):
        raise ValueError("invalid_youtube_link")
    if not video and not (playlist and path == ["playlist"]):
        raise ValueError("invalid_youtube_link")
    return video, playlist


def watch_url(video):
    return "https://www.youtube.com/watch?v=" + video


class TimedSession(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (6, 18))
        return super().request(method, url, **kwargs)


def metadata(video):
    # The watch page also contains metadata for lectures whose owner disables embedding.
    try:
        with TimedSession() as session:
            response = session.get(watch_url(video), params={"hl": "en"})
            response.raise_for_status()
            marker = re.search(r"(?:var\s+)?ytInitialPlayerResponse\s*=\s*", response.text)
            if not marker:
                return {}
            player, _ = json.JSONDecoder().raw_decode(response.text[marker.end():])
        details = player.get("videoDetails") or {}
        micro = player.get("microformat", {}).get("playerMicroformatRenderer", {})
        if micro.get("liveBroadcastDetails", {}).get("isLiveNow"):
            raise MediaError("live_video")
        return {
            "title": details.get("title"), "author": details.get("author"),
            "duration": int(details.get("lengthSeconds") or 0) or None,
            "embeddable": player.get("playabilityStatus", {}).get("playableInEmbed"),
        }
    except (requests.RequestException, ValueError):
        return {}


def _yt_dlp(options, url, timeout):
    command = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings",
               "--socket-timeout", "15", "--retries", "1", *options, "--", url]
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        raise MediaError("youtube_unavailable")
    return result.stdout


def playlist_page(playlist, page):
    first = (page - 1) * PAGE_SIZE + 1
    try:
        output = _yt_dlp(["--flat-playlist", "--dump-single-json", "--playlist-start", str(first),
                          "--playlist-end", str(first + PAGE_SIZE)], "https://www.youtube.com/playlist?list=" + playlist, 40)
        data = json.loads(output)
    except (ValueError, subprocess.TimeoutExpired) as exc:
        raise MediaError("youtube_unavailable") from exc
    entries = data.get("entries") or []
    videos = [{"video_id": e["id"], "title": e.get("title") or e["id"], "duration_seconds": e.get("duration")}
              for e in entries[:PAGE_SIZE] if e and VIDEO_ID.fullmatch(e.get("id") or "")
              and e.get("availability") not in ("private", "premium_only", "subscriber_only")
              and e.get("title") not in ("[Deleted video]", "[Private video]")]
    return {"kind": "playlist", "playlist_id": playlist, "title": data.get("title") or "YouTube",
            "videos": videos, "page": page, "has_more": len(entries) > PAGE_SIZE}


def paragraphs(cues):
    result = []
    for cue in cues:
        content = " ".join(html.unescape(cue.text).split())
        if not content or not all(math.isfinite(x) for x in (cue.start, cue.end)):
            continue
        start = max(0.0, cue.start)
        end = max(start, cue.end)
        prev = result[-1] if result else None
        if (prev and start - prev.end < 2.5 and end - prev.start < 32 and len(prev.text) < 420
                and not (prev.end - prev.start >= 12 and re.search(r"[.!?。！？][\"'’”)]?$", prev.text))):
            prev.end = max(prev.end, end)
            prev.text += " " + content
        else:
            result.append(Cue(start, end, content))
    return result


def captions(video):
    try:
        with TimedSession() as session:
            tracks = sorted(YouTubeTranscriptApi(http_client=session).list(video),
                            key=lambda t: (t.is_generated, t.language_code.split("-")[0] not in ("vi", "en")))
            for track in tracks:
                try:
                    snippets = track.fetch()
                except (NoTranscriptFound, TranscriptsDisabled):
                    continue
                cues = paragraphs(Cue(s.start, s.start + s.duration, s.text) for s in snippets)
                if cues:
                    return cues, track.language_code, "automatic" if track.is_generated else "captions"
    except (VideoUnavailable, AgeRestricted) as exc:
        raise MediaError("video_unavailable") from exc
    except (TranscriptsDisabled, NoTranscriptFound, VideoUnplayable):
        pass
    return [], None, None


def audio_batches(video, resume_seconds, language):
    """Download public audio once and yield time-aligned batches from the cloud ASR service."""
    rate, seconds = 16000, 45
    with tempfile.TemporaryDirectory(prefix="minute-lesson-") as directory:
        folder = Path(directory)
        _yt_dlp(["--no-playlist", "-f", "bestaudio/best", "--max-filesize", "512M",
                 "--match-filter", "!is_live", "-o", str(folder / "source.%(ext)s")], watch_url(video), 420)
        source = next((p for p in folder.glob("source.*") if p.suffix not in (".part", ".ytdl")), None)
        if not source:
            raise MediaError("audio_unavailable")
        path = folder / "chunk.wav"
        command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", str(resume_seconds), "-i", str(source),
                   "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"]
        offset = resume_seconds
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as decoder:
            try:
                while pcm := decoder.stdout.read(rate * 2 * seconds):
                    length = len(pcm) / (rate * 2)
                    with wave.open(str(path), "wb") as wav:
                        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                        wav.writeframes(pcm)
                    payload = asyncio.run(transcribe_audio_file(path, language=language or "auto"))
                    detected = (payload.get("result") or {}).get("language")
                    if detected and detected != "auto":
                        language = detected
                    cues = paragraphs(
                        Cue(offset + min(length, s["start_time"]), offset + min(length, s["end_time"]), s["text"])
                        for s in _extract_whisper_segments(payload)
                    )
                    offset += length
                    yield cues, language or "und", offset
                if decoder.wait() != 0:
                    raise MediaError("audio_unavailable")
            finally:
                if decoder.poll() is None:
                    decoder.kill()
