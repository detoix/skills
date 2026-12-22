"""Resumable private YouTube uploads. Session URLs stay in private storage."""
from http.client import HTTPSConnection, HTTPException
import json
import re
import time
from urllib.parse import urlsplit

from youtube_analytics_pull import save_credentials
from youtube_client import YouTubeError

CHUNK = 8 * 1024 * 1024
HOSTS = {"www.googleapis.com", "youtube.googleapis.com", "upload.youtube.com"}


def request(token, method, url, data, headers):
    target = urlsplit(url)
    if target.scheme != "https" or target.netloc not in HOSTS:
        raise YouTubeError("Unexpected upload destination.")
    connection = HTTPSConnection(target.hostname, timeout=120)
    try:
        path = target.path + ("?" + target.query if target.query else "")
        connection.request(method, path, data, {"Authorization": "Bearer " + token, **headers})
        response = connection.getresponse()
        return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read()
    finally:
        connection.close()


def upload(token, source, plan, digest, session_path):
    size = source.stat().st_size
    if session_path.exists():
        session = json.loads(session_path.read_text(encoding="utf-8"))
        if session["digest"] != digest:
            raise YouTubeError("Pending upload belongs to a different plan. Inspect it before retrying.")
        url = session["url"]
    else:
        body = {"snippet": plan["snippet"], "status": {"privacyStatus": "private", **plan["status"]}}
        notify = str(plan["notifySubscribers"]).lower()
        code, headers, _ = request(
            token, "POST", "https://www.googleapis.com/upload/youtube/v3/videos?"
            f"part=snippet,status&uploadType=resumable&notifySubscribers={notify}",
            json.dumps(body).encode(), {"Content-Type": "application/json",
                                       "X-Upload-Content-Type": "video/mp4",
                                       "X-Upload-Content-Length": str(size)})
        if code not in (200, 201) or not headers.get("location"):
            raise YouTubeError(f"Upload initiation failed (HTTP {code}).")
        url = headers["location"]
        save_credentials(session_path, json.dumps({"digest": digest, "url": url}))

    # Probe after every interruption, including loss of the final response.
    offset = None
    failures = 0
    with source.open("rb") as stream:
        while True:
            if offset is None:
                chunk, span = b"", "*"
            else:
                stream.seek(offset)
                chunk = stream.read(min(CHUNK, size - offset))
                if not chunk:
                    raise YouTubeError("Missing video bytes or final confirmation. Inspect the saved upload.")
                span = f"{offset}-{offset + len(chunk) - 1}"
            try:
                code, headers, payload = request(token, "PUT", url, chunk, {
                    "Content-Type": "video/mp4", "Content-Range": f"bytes {span}/{size}"})
            except (OSError, HTTPException):
                code = 0
            if code in (200, 201):
                result = json.loads(payload)
                if (result["snippet"]["channelId"] != plan["channelId"]
                        or result["status"]["privacyStatus"] != "private"
                        or not re.fullmatch(r"[\w-]{11}", result["id"], re.ASCII)):
                    raise YouTubeError("Upload ownership, ID or privacy could not be verified.")
                return result["id"]
            if code == 308:
                received = headers.get("range")
                match = re.fullmatch(r"bytes=0-(\d+)", received) if received else None
                next_offset = int(match[1]) + 1 if match else 0
                if ((received and not match) or next_offset > size
                        or (offset is not None and not offset < next_offset <= offset + len(chunk))):
                    raise YouTubeError("Unexpected upload acknowledgment. Session preserved.")
                if offset is not None:
                    failures = 0
                offset = next_offset
                continue
            if code not in (0, 408, 429, 500, 502, 503, 504) or failures >= 5:
                raise YouTubeError(f"Upload interrupted (HTTP {code}). Session preserved. Check before resuming.")
            failures += 1
            time.sleep(min(2 ** failures, 20))
            offset = None
