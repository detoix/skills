#!/usr/bin/env python3
"""Check or publish one approved top-level comment through the YouTube Data API."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from youtube_analytics_pull import default_base_dir, local_path


SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_URL = "https://www.googleapis.com/youtube/v3/"


class YouTubeError(Exception):
    """Report a failure without including credentials or raw response bodies."""


def request_json(url, *, label, data=None, headers=None):
    try:
        with urlopen(Request(url, data=data, headers=headers or {}), timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        reason = None
        try:
            payload = json.load(error).get("error")
            if isinstance(payload, dict):
                reasons = payload.get("errors", [])
                reason = reasons[0].get("reason") if reasons else payload.get("status")
            elif isinstance(payload, str):
                reason = payload
        except ValueError:
            pass
        detail = f", {reason}" if isinstance(reason, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,60}", reason) else ""
        raise YouTubeError(f"{label}: HTTP {error.code}{detail}") from None
    except (URLError, TimeoutError, ValueError):
        raise YouTubeError(f"{label}: no usable response from Google.") from None


def saved_access_token(paths):
    failures = []
    for path in paths:
        try:
            token = json.loads(path.read_text(encoding="utf-8"))
            scopes = token.get("scopes", [])
            if isinstance(scopes, str):
                scopes = scopes.split()
            if SCOPE not in scopes:
                failures.append(f"{path.name}: missing youtube.force-ssl scope")
                continue
            fields = {key: token[key] for key in ("client_id", "client_secret", "refresh_token")}
            fields["grant_type"] = "refresh_token"
            response = request_json(TOKEN_URL, label=f"OAuth ({path.name})", data=urlencode(fields).encode())
            return response["access_token"]
        except FileNotFoundError:
            failures.append(f"{path.name}: not found")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            failures.append(f"{path.name}: unreadable or incomplete OAuth credentials")
        except YouTubeError as error:
            failures.append(str(error))
    raise YouTubeError("Saved publishing authorization unavailable. " + "; ".join(failures))


def youtube(access_token, resource, query, body=None):
    headers = {"Authorization": f"Bearer {access_token}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode()
    return request_json(API_URL + resource + "?" + urlencode(query), label=resource, data=data, headers=headers)


def verify_video(access_token, video_id):
    channels = youtube(access_token, "channels", {"part": "snippet", "mine": "true"})["items"]
    videos = youtube(access_token, "videos", {"part": "snippet", "id": video_id})["items"]
    if not videos:
        raise YouTubeError(f"Video {video_id} was not found or is inaccessible.")
    video = videos[0]["snippet"]
    if [channel["id"] for channel in channels] != [video["channelId"]]:
        raise YouTubeError("The token does not identify a single channel that owns this video.")
    return channels[0], video


def matching_comment(access_token, video_id, author_id, text, thread_id=None):
    query = {"part": "snippet", "textFormat": "plainText"}
    if thread_id:
        query["id"] = thread_id
    else:
        query.update(videoId=video_id, maxResults=100)
    while True:
        page = youtube(access_token, "commentThreads", query)
        for thread in page.get("items", []):
            snippet = thread["snippet"]
            comment = snippet["topLevelComment"]["snippet"]
            content = comment.get("textOriginal", comment.get("textDisplay", ""))
            if (
                snippet["videoId"] == video_id
                and comment.get("authorChannelId", {}).get("value") == author_id
                and content == text
            ):
                return thread
        if not page.get("nextPageToken"):
            return None
        query["pageToken"] = page["nextPageToken"]


def report(status, video_id, thread, **details):
    result = {"status": status, "video_id": video_id, **details}
    if thread:
        comment_id = thread["snippet"]["topLevelComment"]["id"]
        result["url"] = "https://www.youtube.com/watch?" + urlencode({"v": video_id, "lc": comment_id})
    print(json.dumps(result, ensure_ascii=False), flush=True)


def publish_comment(access_token, video_id, author_id, text):
    body = {"snippet": {
        "videoId": video_id,
        "topLevelComment": {"snippet": {"textOriginal": text}},
    }}
    try:
        inserted = youtube(access_token, "commentThreads", {"part": "snippet"}, body)
    except YouTubeError as error:
        raise YouTubeError(f"One POST was attempted. Check the existing comments before retrying. {error}") from None

    for attempt in range(3):
        if attempt:
            time.sleep(2)
        try:
            thread = matching_comment(access_token, video_id, author_id, text, inserted["id"])
        except YouTubeError as error:
            report("accepted_visibility_unconfirmed", video_id, inserted, detail=str(error))
            return 1
        if thread and thread["snippet"].get("isPublic"):
            report("published", video_id, thread)
            return 0
    report("accepted_visibility_unconfirmed", video_id, inserted)
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Check access, video, and matching comments without posting.")
    mode.add_argument("--publish", action="store_true", help="Submit the approved text once and verify public visibility.")
    parser.add_argument("--video-id", required=True, help="YouTube video ID.")
    parser.add_argument("--token", type=local_path, help="Use this saved OAuth token file.")
    parser.add_argument("--text", required=True, help="Approved comment text.")
    args = parser.parse_args()
    text = args.text.strip()
    if not text or len(text) > 10_000:
        parser.error("comment text must be 1 to 10,000 characters")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", args.video_id):
        parser.error("--video-id must be an 11-character YouTube video ID")

    secrets = default_base_dir() / "secrets"
    paths = [args.token] if args.token else [
        secrets / "youtube_manage_token.json",
        secrets / "youtube_token.json",
    ]
    try:
        access_token = saved_access_token(paths)
        channel, video = verify_video(access_token, args.video_id)
        existing = matching_comment(access_token, args.video_id, channel["id"], text)
        if existing:
            public = bool(existing["snippet"].get("isPublic"))
            report("already_public" if public else "already_exists_visibility_unconfirmed", args.video_id, existing)
            return int(not public)
        if args.check:
            report("ready", args.video_id, None, title=video["title"], channel=channel["snippet"]["title"])
            return 0
        return publish_comment(access_token, args.video_id, channel["id"], text)
    except YouTubeError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
