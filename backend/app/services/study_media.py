"""Private lesson recordings and time-aligned video frames."""
import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import time
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException

from app.core.config import get_settings

ROOT = Path(os.getenv("STUDY_MEDIA_DIR", "lesson_media"))
MAX_BYTES = 512 * 1024 * 1024


class MediaError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def path(media_id):
    return ROOT / (str(UUID(str(media_id))) + ".mp4")


def duration(recording):
    command = ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-f", "mov",
               "-show_entries", "stream=codec_type,codec_name:format=duration", "-of", "json", str(recording)]
    try:
        data = json.loads(subprocess.check_output(command, stderr=subprocess.DEVNULL, timeout=15))
        streams = data["streams"]
        if not any(s["codec_name"] == "h264" for s in streams) or not any(s["codec_type"] == "audio" for s in streams):
            raise ValueError
        seconds = float(data["format"]["duration"])
        if not 0 < seconds <= 28800:
            raise ValueError
        return seconds
    except (ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise HTTPException(422, "invalid_recording") from exc


def frame_at(media_id, seconds):
    return read_frame(str(path(media_id)), seconds, "file,pipe")


def read_frame(source, seconds, protocols):
    command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", protocols, "-f", "mov",
               "-ss", str(seconds), "-i", source, "-frames:v", "1", "-vf",
               "scale='min(1440,iw)':-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-threads", "1", "pipe:1"]
    try:
        jpeg = subprocess.check_output(command, stderr=subprocess.DEVNULL, timeout=12)
        if jpeg and len(jpeg) <= 1000000:
            return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def ticket(meeting_id, media_id, user, expires):
    value = f"study-media/{meeting_id}/{media_id}/{user}/{expires}".encode()
    return hmac.new(get_settings().secret_key.encode(), value, hashlib.sha256).hexdigest()


def playback_params(meeting_id, media_id, user):
    expires = int(time.time()) + 21600
    return f"user={user}&expires={expires}&sig={ticket(meeting_id, media_id, user, expires)}"


def byte_range(value, size):
    if not value:
        return 0, size - 1
    m = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", value)
    if m and any(m.groups()):
        first, last = m.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(int(last), size - 1) if first and last else size - 1
        if start <= end and start < size:
            return start, end
    raise HTTPException(416, headers={"Content-Range": f"bytes */{size}"})


def blocks(recording, start, end):
    with recording.open("rb") as stream:
        stream.seek(start)
        remaining = end - start + 1
        while remaining:
            block = stream.read(min(remaining, 256 * 1024))
            if not block:
                break
            yield block
            remaining -= len(block)
