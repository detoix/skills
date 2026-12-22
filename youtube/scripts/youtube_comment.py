#!/usr/bin/env python3
"""Check or publish one approved comment or reply through the YouTube Data API."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from urllib.parse import urlencode

from youtube_analytics_pull import local_path
from youtube_client import YouTubeError, publishing_token, youtube


def verify_video(access_token, video_id):
    channels = youtube(access_token, "channels", {"part": "snippet", "mine": "true"})["items"]
    videos = youtube(access_token, "videos", {"part": "snippet", "id": video_id})["items"]
    if not videos:
        raise YouTubeError(f"Video {video_id} was not found or is inaccessible.")
    video = videos[0]["snippet"]
    if [channel["id"] for channel in channels] != [video["channelId"]]:
        raise YouTubeError("The token does not identify a single channel that owns this video.")
    return channels[0], video


def check_parent(token, video_id, parent):
    items = youtube(token, "comments", {"part": "snippet", "id": parent}).get("items", [])
    if (len(items) != 1 or items[0]["id"] != parent
            or items[0]["snippet"].get("videoId") != video_id or items[0]["snippet"].get("parentId")):
        raise YouTubeError("Expected a top-level comment on the selected video.")


def matching_comment(token, video_id, author_id, text, parent=None, inserted_id=None):
    resource = "comments" if parent else "commentThreads"
    query = {"part": "snippet", "textFormat": "plainText"}
    if inserted_id:
        query["id"] = inserted_id
    else:
        query["parentId" if parent else "videoId"] = parent or video_id
        query["maxResults"] = 100
    while True:
        page = youtube(token, resource, query)
        for row in page.get("items", []):
            comment = row if parent else row["snippet"]["topLevelComment"]
            sn = comment["snippet"]
            if (sn.get("videoId", row["snippet"].get("videoId")) == video_id
                    and sn.get("parentId") == parent
                    and sn.get("authorChannelId", {}).get("value") == author_id
                    and sn.get("textOriginal", sn.get("textDisplay", "")) == text):
                public = (sn.get("moderationStatus") == "published" if parent
                          else bool(row["snippet"].get("isPublic")))
                return comment["id"], public
        if not page.get("nextPageToken"):
            return None
        query["pageToken"] = page["nextPageToken"]


def report(status, video_id, comment_id=None, **details):
    result = {"status": status, "video_id": video_id, **details}
    if comment_id:
        result["url"] = "https://www.youtube.com/watch?" + urlencode({"v": video_id, "lc": comment_id})
    print(json.dumps(result, ensure_ascii=False), flush=True)


def publish_comment(token, video_id, author_id, text, parent=None):
    if parent:
        resource = "comments"
        snippet = {"parentId": parent, "textOriginal": text}
    else:
        resource = "commentThreads"
        snippet = {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}
    try:
        inserted = youtube(token, resource, {"part": "snippet"}, {"snippet": snippet})
    except YouTubeError as error:
        raise YouTubeError(f"One POST was attempted. Check existing comments before retrying. {error}") from None

    for attempt in range(3):
        if attempt:
            time.sleep(2)
        try:
            match = matching_comment(token, video_id, author_id, text, parent, inserted["id"])
        except YouTubeError:
            break
        if match and match[1]:
            report("published", video_id, match[0])
            return 0
    comment_id = inserted["id"] if parent else inserted["snippet"]["topLevelComment"]["id"]
    report("accepted_visibility_unconfirmed", video_id, comment_id)
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Check access, video, and matching comments without posting.")
    mode.add_argument("--publish", action="store_true", help="Submit the approved text once and verify public visibility.")
    parser.add_argument("--video-id", required=True, help="YouTube video ID.")
    parser.add_argument("--parent-id", help="Reply to this top-level comment on the selected video.")
    parser.add_argument("--channel-id", help="Require this authorized channel ID.")
    parser.add_argument("--token", type=local_path, help="Use this saved OAuth token file.")
    parser.add_argument("--text", required=True, help="Approved comment text.")
    args = parser.parse_args()
    if args.parent_id is not None and not re.fullmatch(r"[a-zA-Z0-9_.-]+", args.parent_id):
        parser.error("Expected one parent comment ID")
    text = args.text.strip()
    if not text or len(text) > 10_000:
        parser.error("comment text must be 1 to 10,000 characters")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", args.video_id):
        parser.error("--video-id must be an 11-character YouTube video ID")

    try:
        access_token = publishing_token(args.token)
        channel, video = verify_video(access_token, args.video_id)
        if args.channel_id is not None and channel["id"] != args.channel_id:
            raise YouTubeError("Account mismatch.")
        if args.parent_id:
            check_parent(access_token, args.video_id, args.parent_id)
        existing = matching_comment(access_token, args.video_id, channel["id"], text, args.parent_id)
        if existing:
            comment_id, public = existing
            report("already_public" if public else "already_exists_visibility_unconfirmed", args.video_id, comment_id)
            return int(not public)
        if args.check:
            report("ready", args.video_id, parent=args.parent_id, title=video["title"], channel=channel["snippet"]["title"])
            return 0
        return publish_comment(access_token, args.video_id, channel["id"], text, args.parent_id)
    except YouTubeError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
