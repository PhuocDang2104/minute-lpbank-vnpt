"""Public YouTube sources, original caption tracks and incremental Whisper transcription."""
import asyncio
import html
import json
from functools import lru_cache
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

import requests
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    AgeRestricted, NoTranscriptFound, TranscriptsDisabled, VideoUnavailable, VideoUnplayable,
)

from app.services.asr_service import transcribe_audio_file
from app.services import study_ai
from app.services import study_media
from app.services.study_media import MediaError
from app.services.video_inference_service import _extract_whisper_segments

VIDEO_ID = re.compile(r"^[\w-]{11}$", re.ASCII)
LIST_ID = re.compile(r"^[\w-]{2,100}$", re.ASCII)
PAGE_SIZE = 50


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
        if not details and player.get("playabilityStatus", {}).get("status") in ("ERROR", "LOGIN_REQUIRED"):
            raise MediaError("video_unavailable")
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


@lru_cache(maxsize=64)
def _public_video_stream(video, time_bucket):
    # Signed media links are short-lived. Reuse them briefly for follow-up questions.
    output = _yt_dlp(["--no-playlist", "-f", "bv[ext=mp4][protocol=https][height<=720]/b[ext=mp4][protocol=https]", "-g"], watch_url(video), 15)
    stream = output.strip()
    url = urlsplit(stream)
    if url.scheme != "https" or not (url.hostname or "").endswith(".googlevideo.com") or url.username or url.password:
        raise MediaError("video_unavailable")
    return stream


def public_frame_at(video, seconds):
    if not VIDEO_ID.fullmatch(video or ""):
        return None
    try:
        stream = _public_video_stream(video, int(time.time() // 300))
        return study_media.read_frame(stream, seconds, "https,tls,tcp")
    except (OSError, ValueError, subprocess.SubprocessError, MediaError):
        return None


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


PUBLISHER_CAPTIONS = {
    "aircAruvnKk": "2017/neural-networks", "IHZwWFHWa-w": "2017/gradient-descent",
    "Ilg3gGewQ5U": "2017/backpropagation", "tIeHLnjs5U8": "2017/backpropagation-calculus",
    "LPZh9BOjkQs": "2024/mini-llm", "wjZofJX0v4M": "2024/gpt",
    "eMlx5fFNoYc": "2024/attention", "9-Jl0dxWQs8": "2024/mlp",
}


@lru_cache(maxsize=24)
def publisher_words(video):
    folder = PUBLISHER_CAPTIONS.get(video)
    if not folder:
        return []
    base = "https://raw.githubusercontent.com/3b1b/captions/main/" + folder
    with TimedSession() as session:
        response = session.get(base + "/english/word_timings.json")
        response.raise_for_status()
        return [[w.strip(), s, e] for w, s, e in response.json()
                if isinstance(w, str) and w.strip() and 0 <= s <= e]


def captions(video):
    folder = PUBLISHER_CAPTIONS.get(video)
    if folder:
        base = "https://raw.githubusercontent.com/3b1b/captions/main/" + folder
        try:
            with TimedSession() as session:
                url = session.get(base + "/video_url.txt")
                url.raise_for_status()
                if parse_link(url.text.strip())[0] == video:
                    response = session.get(base + "/english/sentence_timings.json")
                    response.raise_for_status()
                    cues = [Cue(float(s), float(e), t) for t, s, e in response.json() if t.strip()]
                    if cues:
                        return cues, "en", "captions"
        except (requests.RequestException, TypeError, ValueError):
            pass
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


def audio_batches(video, resume_seconds, language, media_path=None):
    """Download public audio once and yield time-aligned batches from the cloud ASR service."""
    use_gpt = study_ai.enabled()
    rate, seconds = 16000, 10 if use_gpt else 45
    with tempfile.TemporaryDirectory(prefix="minute-lesson-") as directory:
        folder = Path(directory)
        source = media_path
        if source is None:
            for attempt in range(2):
                try:
                    _yt_dlp(["--no-playlist", "-f", "bestaudio/best", "--max-filesize", "512M",
                             "--match-filter", "!is_live", "-o", str(folder / "source.%(ext)s")], watch_url(video), 420)
                    break
                except (MediaError, subprocess.TimeoutExpired):
                    if attempt:
                        raise
                    time.sleep(3)
            source = next((p for p in folder.glob("source.*") if p.suffix not in (".part", ".ytdl")), None)
        if not source:
            raise MediaError("audio_unavailable")
        path = folder / "chunk.wav"
        command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file,pipe", "-ss", str(resume_seconds), "-i", str(source),
                   "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"]
        offset = resume_seconds
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as decoder:
            try:
                while pcm := decoder.stdout.read(rate * 2 * seconds):
                    length = len(pcm) / (rate * 2)
                    with wave.open(str(path), "wb") as wav:
                        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                        wav.writeframes(pcm)
                    if use_gpt:
                        # Timestamp each decoded audio window, including across queue restarts.
                        import audioop
                        speech = study_ai.transcribe(path) if audioop.rms(pcm, 2) > 16 else ""
                        offset += length
                        yield [Cue(offset - length, offset, speech)] if speech else [], language or "und", offset
                        continue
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


def fetch_recording(video):
    """Ingest a publisher's original or a YouTube asset approved for cloud storage."""
    originals = json.loads(os.getenv("STUDY_ORIGINAL_URLS") or "{}")
    origin = originals.get(video)
    approved = video in os.getenv("STUDY_APPROVED_YOUTUBE_IDS", "").split(",")
    if not origin and not approved:
        return None
    media_id = uuid4()
    final = study_media.path(media_id)
    final.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=final.parent) as folder:
        recording = Path(folder) / "recording.mp4"
        if origin:
            if urlsplit(origin).scheme != "https":
                raise MediaError("invalid_recording")
            with TimedSession() as session, session.get(origin, stream=True) as response:
                response.raise_for_status()
                size = 0
                with recording.open("wb") as dest:
                    for block in response.iter_content(256 * 1024):
                        size += len(block)
                        if size > study_media.MAX_BYTES:
                            raise MediaError("recording_too_large")
                        dest.write(block)
        else:
            _yt_dlp(["--no-playlist", "--match-filter", "!is_live", "--max-filesize", "512M",
                     "-f", "b[ext=mp4][vcodec^=avc1]/bv[ext=mp4][vcodec^=avc1][height<=720]+ba[ext=m4a]",
                     "--merge-output-format", "mp4", "-o", str(recording)], watch_url(video), 600)
        if not recording.is_file() or recording.stat().st_size > study_media.MAX_BYTES:
            raise MediaError("invalid_recording")
        duration = study_media.duration(recording)
        recording.replace(final)
    return media_id, duration
