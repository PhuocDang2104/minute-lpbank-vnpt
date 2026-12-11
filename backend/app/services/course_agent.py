"""Resolve learner requests to actual YouTube playlists before enqueuing lessons."""
import json
import re

import requests

from app.services import youtube_service as yt


def resolve(prompt):
    query = re.sub(r"^(?:(?:tôi|mình) muốn học|i want to (?:study|learn)|học khóa)\s*", "", prompt.strip(), flags=re.I)
    folded = query.casefold()
    if ("3blue1brown" in folded or "3b1b" in folded) and any(k in folded for k in ("neural", "nơ-ron", "nơ ron", "mạng thần kinh")):
        return "PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi"
    if "stanford" in folded and ("cs231n" in folded or "computer vision" in folded):
        if "2017" in folded:
            return "PL3FW7Lu3i5JvHM8ljYj-zLfQRF3EO8sYv"
        return "PLoROMvodv4rOmsNzYBMe0gJY2XS8AQg16"
    try:
        with yt.TimedSession() as session:
            r = session.get("https://www.youtube.com/results", params={"search_query": query, "sp": "EgIQAw=="})
            r.raise_for_status()
            marker = re.search(r"ytInitialData\s*=\s*", r.text)
            if marker:
                data, _ = json.JSONDecoder().raw_decode(r.text[marker.end():])
                for section in data.get("contents", {}).get("twoColumnSearchResultsRenderer", {}).get("primaryContents", {}).get("sectionListRenderer", {}).get("contents", []):
                    for item in section.get("itemSectionRenderer", {}).get("contents", []):
                        renderer = item.get("playlistRenderer") or item.get("lockupViewModel") or {}
                        pid = renderer.get("playlistId") or renderer.get("contentId") or ""
                        if pid.startswith("PL") and yt.LIST_ID.fullmatch(pid):
                            return pid
    except (ValueError, requests.RequestException) as exc:
        raise yt.MediaError("youtube_unavailable") from exc
    raise yt.MediaError("course_not_found")
