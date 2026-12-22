"""Read an owned upload queue and public video comments without logging in interactively."""
import argparse
from datetime import datetime, timezone
import json
import re
import sys
from urllib.parse import urlencode

from youtube_comment import YouTubeError, saved_access_token, youtube, default_base_dir


def pages(get, resource, query, limit=10):
    rows = []
    query = dict(query)
    for _ in range(limit):
        result = get(resource, query)
        rows.extend(result.get("items", []))
        token = result.get("nextPageToken")
        if not token:
            return rows, True
        query["pageToken"] = token
    return rows, False


def uploads(get, playlist, pins):
    items, complete = pages(get, "playlistItems", dict(
        playlistId=playlist, part="contentDetails", maxResults=50,
        fields="nextPageToken,items(contentDetails/videoId)"))
    # Keep playlist order for the recent window. Pins only extend the selection.
    playlist_ids = [item["contentDetails"]["videoId"] for item in items]
    ids = list(dict.fromkeys([*playlist_ids, *pins]))
    rows = {}
    for i in range(0, len(ids), 50):
        result = get("videos", dict(
            id=",".join(ids[i:i+50]), part="snippet,status,contentDetails",
            fields="items(id,snippet(channelId,title,publishedAt),status(privacyStatus,publishAt,uploadStatus),contentDetails(duration,caption))"
        ))
        rows.update((row["id"], row) for row in result.get("items", []))
    return [rows[key] for key in ids if key in rows], complete, sorted(set(ids) - rows.keys())


def unanswered(get, owner):
    threads, full = pages(get, "commentThreads", dict(
        allThreadsRelatedToChannelId=owner, part="snippet,replies",
        maxResults=100, order="time", textFormat="plainText",
        moderationStatus="published"), limit=4)
    result = []
    for item in threads:
        sn = item["snippet"]
        root = sn["topLevelComment"]
        replies = item.get("replies", {}).get("comments", [])
        if len(replies) < sn["totalReplyCount"]:
            replies, done = pages(get, "comments", dict(
                parentId=root["id"], part="snippet", maxResults=100, textFormat="plainText"))
            if not done or len(replies) < sn["totalReplyCount"]:
                full = False
                continue
        # A viewer can ask a follow-up after the channel has already replied.
        last = max([root, *replies], key=lambda c: datetime.fromisoformat(
            c["snippet"]["publishedAt"].replace("Z", "+00:00")))
        msg = last["snippet"]
        author = msg.get("authorChannelId", {}).get("value")
        if author == owner:
            continue
        if not author:
            full = False
        result.append(dict(video=sn.get("videoId"), parent=root["id"], id=last["id"],
                           at=msg["publishedAt"], text=msg["textDisplay"][:1200],
                           can_reply=sn.get("canReply"), author_known=bool(author),
                           url="https://www.youtube.com/watch?" + urlencode(
                               {"v": sn.get("videoId", ""), "lc": last["id"]})))
    return sorted(result, key=lambda x: x["at"], reverse=True), full


def inspect(get, expected, pins):
    channels = get("channels", dict(part="contentDetails", mine="true"))["items"]
    if [c["id"] for c in channels] != [expected]:
        raise YouTubeError("Account mismatch. Select the matching authorization directory.")
    out = dict(channel=expected, checked=datetime.now(timezone.utc).isoformat())
    try:
        playlist = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        videos, complete, missing = uploads(get, playlist, pins)
        if any(v["snippet"]["channelId"] != expected for v in videos):
            raise YouTubeError("Video owner mismatch.")
        out.update(scanned=len(videos), complete=complete, missing=missing, videos=[
            dict(id=v["id"], title=v["snippet"]["title"], public_since=v["snippet"].get("publishedAt")
                 if v["status"]["privacyStatus"] == "public" else None,
                 **v["status"], **v.get("contentDetails", {}))
            for i, v in enumerate(videos)
            if i < 12 or v["id"] in pins or v["status"].get("publishAt")
            or v["status"].get("uploadStatus") in ("failed", "rejected")])
    except YouTubeError as err:
        out["queue_error"] = str(err)
    try:
        out["unanswered"], out["threads_complete"] = unanswered(get, expected)
    except YouTubeError as err:
        out["comments_error"] = str(err)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel-id", required=True)
    parser.add_argument("--pin", action="append", default=[], help="Also check this video, even if private.")
    args = parser.parse_args()
    if not re.fullmatch(r"UC[\w-]{22}", args.channel_id, re.ASCII) or any(
            not re.fullmatch(r"[\w-]{11}", x, re.ASCII) for x in args.pin):
        parser.error("Expected channel and video IDs.")
    base = default_base_dir() / "secrets"
    try:
        token = saved_access_token([base / "youtube_manage_token.json", base / "youtube_token.json"])
        data = inspect(lambda r, q: youtube(token, r, q), args.channel_id, args.pin)
    except YouTubeError as err:
        print(str(err), file=sys.stderr)
        return 1
    print(json.dumps(data, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
