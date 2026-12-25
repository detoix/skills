#!/usr/bin/env python3
"""Check or apply one approved private upload or a targeted edit to an owned video."""
import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys
import time
from uuid import uuid4

from youtube_analytics_pull import default_base_dir, save_credentials
from youtube_client import YouTubeError, owned_channel, publishing_token, youtube
from youtube_review import uploads
from youtube_upload import upload

SNIPPET = {"title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage"}
STATUS = {"selfDeclaredMadeForKids", "containsSyntheticMedia", "embeddable", "publicStatsViewable", "license"}
FIELDS = {"channelId", "videoId", "video", "snippet", "status", "thumbnail", "captions",
          "publishAt", "notifySubscribers"}


def require(condition, message):
    if not condition:
        raise YouTubeError(message)


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None and not dt.microsecond, "Use whole seconds and a UTC offset.")
    return dt.astimezone(timezone.utc)


def future(value):
    require(instant(value) > datetime.now(timezone.utc), "Publication time must still be in the future.")


def asset(root, value, extensions):
    require(isinstance(value, str) and value, "Expected a file path.")
    path = (root / value).resolve()
    require(path.is_file() and path.stat().st_size and path.suffix.lower() in extensions,
            f"Missing, empty or unsupported file: {path.name}")
    return path


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare(path):
    plan = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(plan, dict) and not plan.keys() - FIELDS, "Invalid or unknown publication fields.")
    require(re.fullmatch(r"UC[\w-]{22}", plan["channelId"], re.ASCII), "Invalid channel ID.")
    require(("video" in plan) != ("videoId" in plan), "Supply either video or videoId.")
    snippet, status = plan.get("snippet", {}), plan.get("status", {})
    require(isinstance(snippet, dict) and not snippet.keys() - SNIPPET, "Invalid snippet fields.")
    require(isinstance(status, dict) and not status.keys() - STATUS, "Invalid status fields.")
    for key, value in snippet.items():
        if key == "tags":
            require(isinstance(value, list) and all(isinstance(t, str) and t.strip() for t in value),
                    "Expected a list of tags.")
        else:
            require(isinstance(value, str) and (value.strip() or key == "description"), f"Invalid {key}.")
    if "title" in snippet:
        require(len(snippet["title"]) <= 100, "Title exceeds 100 characters.")
    if "description" in snippet:
        require(len(snippet["description"].encode()) <= 5000, "Description exceeds 5000 bytes.")
    for key, value in status.items():
        require(value in ("youtube", "creativeCommon") if key == "license" else type(value) is bool,
                f"Invalid {key}.")
    files = {}
    if "video" in plan:
        files["video"] = asset(path.parent, plan["video"], {".mp4"})
        require({"title", "categoryId"} <= snippet.keys(), "Upload requires a title and categoryId.")
        require({"selfDeclaredMadeForKids", "containsSyntheticMedia"} <= status.keys(),
                "Declare audience and synthetic media for each upload.")
        require(type(plan.get("notifySubscribers")) is bool, "Specify notifySubscribers for the upload.")
    else:
        require(re.fullmatch(r"[\w-]{11}", plan["videoId"], re.ASCII), "Invalid video ID.")
        require("notifySubscribers" not in plan, "notifySubscribers applies only to uploads.")
        require(snippet or status or {"thumbnail", "captions", "publishAt"} & plan.keys(), "Empty edit.")
    if "publishAt" in plan:
        plan["publishAt"] = instant(plan["publishAt"]).strftime("%Y-%m-%dT%H:%M:%SZ")
        future(plan["publishAt"])
    if "thumbnail" in plan:
        files["thumbnail"] = asset(path.parent, plan["thumbnail"], {".jpg", ".jpeg", ".png"})
        require(files["thumbnail"].stat().st_size <= 2 * 1024**2, "Thumbnail exceeds 2 MiB.")
    if "captions" in plan:
        cap = plan["captions"]
        require(isinstance(cap, dict) and set(cap) == {"file", "language", "name"}
                and all(isinstance(v, str) and v.strip() for v in cap.values()), "Invalid caption settings.")
        files["captions"] = asset(path.parent, cap["file"], {".srt", ".vtt"})
    hashes = {}
    for key, file in files.items():
        hashes[key] = file_hash(file)
    digest = hashlib.sha256(json.dumps([plan, hashes], sort_keys=True).encode()).hexdigest()
    return plan, files, hashes, digest


@contextmanager
def exclusive(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "publish.lock").open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise YouTubeError("Cannot lock this channel for publication.") from None
        yield


def video(get, channel, vid):
    data = get("videos", dict(id=vid, part="snippet,status,contentDetails,processingDetails,localizations"))
    rows = data.get("items", [])
    require(len(rows) == 1 and rows[0]["id"] == vid and rows[0]["snippet"]["channelId"] == channel,
            "Missing video or unexpected owner.")
    return rows[0]


def guard(row, plan, unlisted=False):
    """Accept an unlisted video only while this tool holds it open."""
    status = row["status"]
    if "video" in plan or "publishAt" in plan:
        require(status["privacyStatus"] == "private" or (unlisted and status["privacyStatus"] == "unlisted"),
                "Scheduling and upload completion require a private video.")
        if status.get("publishAt"):
            require("publishAt" in plan and instant(status["publishAt"]) == instant(plan["publishAt"]),
                    "Video already has another publication time.")
    require(status.get("uploadStatus") not in ("failed", "rejected", "deleted"), "Video upload failed.")
    processing = row.get("processingDetails", {}).get("processingStatus")
    require(processing not in ("failed", "terminated"), "Processing failed.")
    return processing == "succeeded" or (not processing and status.get("uploadStatus") == "processed")


def poll(read, ready, message, attempts=20):
    for attempt in range(attempts):
        if attempt:
            time.sleep(3)
        row = read()
        if ready(row):
            return row
    raise YouTubeError(message)


def tracks(get, vid, cap):
    rows = get("captions", dict(part="snippet", videoId=vid)).get("items", [])
    return [r for r in rows if r["snippet"]["language"] == cap["language"]
            and r["snippet"].get("trackKind", "").lower() != "asr"]


def insert_track(api, vid, cap, data):
    boundary = uuid4().hex
    meta = {"snippet": dict(videoId=vid, language=cap["language"], name=cap["name"], isDraft=False)}
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + json.dumps(meta).encode()
            + f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
            + data + f"\r\n--{boundary}--\r\n".encode())
    return api("captions", dict(part="snippet", uploadType="multipart"), media=body,
               mime=f"multipart/related; boundary={boundary}")["id"]


def media_bytes(path, expected):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, "Media changed after approval.")
    return data


def matches(row, plan, acknowledged):
    for key, expected in plan.get("snippet", {}).items():
        if key == "tags":
            if sorted(row["snippet"].get(key, [])) != sorted(expected):
                return False
        elif row["snippet"].get(key, "") != expected:
            return False
    for key, expected in plan.get("status", {}).items():
        actual = row["status"].get(key)
        if key == "containsSyntheticMedia" and actual is None:
            actual = acknowledged
        if actual != expected:
            return False
    lang = row["snippet"].get("defaultLanguage")
    localized = row.get("localizations", {}).get(lang)
    if localized and any(localized.get(k) != v for k, v in plan.get("snippet", {}).items()
                         if k in ("title", "description")):
        return False
    return "thumbnail" not in plan or row["contentDetails"].get("hasCustomThumbnail") is True


def update_parts(api, row, plan):
    body = {}
    for name, keys in (("snippet", SNIPPET), ("status", STATUS | {"privacyStatus", "publishAt"})):
        changes = plan.get(name)
        if changes:
            body[name] = {k: v for k, v in row[name].items() if k in keys}
            body[name].update(changes)
    if "status" in body and body["status"]["privacyStatus"] != "private":
        body["status"].pop("publishAt", None)
    # A default-language localization can otherwise keep showing an old title.
    if "snippet" in body:
        snippet = body["snippet"]
        lang = snippet.get("defaultLanguage")
        if lang in row.get("localizations", {}) and {"title", "description"} & plan["snippet"].keys():
            body["localizations"] = dict(row["localizations"])
            body["localizations"][lang] = dict(title=snippet["title"], description=snippet.get("description", ""))
    return api("videos", {"part": ",".join(body)}, {"id": row["id"], **body}, method="PUT")


def run(prepared, mode, home, token):
    plan, files, hashes, digest = prepared
    channel = plan["channelId"]
    directory = home / "publishing" / channel
    key = hashes.get("video") or plan["videoId"]
    receipt = directory / (key + ".json")
    session = home / "secrets" / channel / (key + ".upload.json")

    def api(*args, **kwargs):
        return youtube(token, *args, **kwargs)

    def save(**fields):
        state.update(fields)
        save_credentials(receipt, json.dumps(state, indent=2, ensure_ascii=False))

    with exclusive(directory) if mode in ("apply", "unlist") else nullcontext():
        account = owned_channel(api, channel)
        state = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}
        vid = plan.get("videoId") or state.get("videoId")
        when = plan.get("publishAt")
        if when and mode != "verify":
            future(when)
        report = dict(channelId=channel, videoId=vid, plan=plan, sha256=hashes, digest=digest)
        if mode != "verify" and (when or not vid):
            playlist = account["contentDetails"]["relatedPlaylists"]["uploads"]
            recent, complete, missing = uploads(api, playlist, [])
            report.update(scanned=len(recent), complete=complete, missing=missing)
            for item in recent:
                require(item["snippet"]["channelId"] == channel, "Unexpected owner in upload queue.")
                if not vid and not session.exists() and item["snippet"]["title"] == plan["snippet"]["title"]:
                    raise YouTubeError(f"Matching upload exists: {item['id']}. Check before inserting.")
                slot = item["status"].get("publishAt")
                if when and slot and item["id"] != vid and instant(slot) == instant(when):
                    raise YouTubeError(f"Publication slot already used by {item['id']}.")
        if not vid:
            require(mode in ("check", "apply"), "No recorded upload for this plan.")
            if mode == "check":
                return dict(report, action="resume" if session.exists() else "upload privately")
            vid = upload(token, files["video"], plan, digest, session)
            save(videoId=vid, channelId=channel, sourceSha256=hashes["video"], sourceVerified=False)
            session.unlink(missing_ok=True)
            require(file_hash(files["video"]) == hashes["video"],
                    "Source changed during upload. Inspect the private video before proceeding.")
            save(sourceVerified=True)
        if "video" in plan:
            require(state.get("sourceVerified") and state.get("sourceSha256") == hashes["video"]
                    and state.get("channelId") == channel, "Inspect the unverified upload before proceeding.")

        def read():
            return video(api, channel, vid)

        def ready(row):
            return guard(row, plan, mode != "verify" and state.get("unlisted", False))

        row = read()
        cap = plan.get("captions")
        if mode == "verify":
            require(ready(row), "Video not processed yet.")
            if "thumbnail" in files:
                require(state.get("thumbnailSha256") == hashes["thumbnail"], "No matching thumbnail receipt.")
            if cap:
                require(state.get("captionSha256") == hashes["captions"], "No matching caption receipt.")
        else:
            ready(row)
            if cap:
                require(not state.get("captionPending"), "Check the previous caption request before retrying.")
                existing = tracks(api, vid, cap)
                if existing:
                    require(state.get("captionSha256") == hashes["captions"]
                            and any(t["id"] == state.get("captionId") for t in existing),
                            "Manual captions already exist. Check the track before changing it.")
        if mode == "check":
            return dict(report, action="edit", currentTitle=row["snippet"]["title"],
                        currentPrivacy=row["status"]["privacyStatus"], currentSchedule=row["status"].get("publishAt"))

        if mode == "unlist":
            require(when, "The plan has no publication time to restore.")
            if row["status"]["privacyStatus"] == "private":
                require(row["status"].get("publishAt"), "Only a scheduled video can be unlisted.")
                require(instant(when) - datetime.now(timezone.utc) > timedelta(minutes=15),
                        "Too close to the publication time.")
                save(unlisted=True)
                update_parts(api, row, {"status": {**plan.get("status", {}), "privacyStatus": "unlisted"}})
            poll(read, lambda r: r["status"]["privacyStatus"] == "unlisted", "Unlisting unconfirmed. Check the video.")
            return dict(report, action="unlisted until --apply restores the schedule")

        if mode == "apply":
            row = poll(read, ready, "Video still processing. Resume later.", 60)
            if "thumbnail" in files and (state.get("thumbnailDigest") != digest
                                         or not row["contentDetails"].get("hasCustomThumbnail")):
                path = files["thumbnail"]
                result = api("thumbnails/set", dict(videoId=vid, uploadType="media"),
                             media=media_bytes(path, hashes["thumbnail"]),
                             mime="image/png" if path.suffix.lower() == ".png" else "image/jpeg")
                require(result.get("items"), "Thumbnail not acknowledged.")
                save(thumbnailDigest=digest, thumbnailSha256=hashes["thumbnail"])
            if cap and not existing and state.get("captionSha256") != hashes["captions"]:
                data = media_bytes(files["captions"], hashes["captions"])
                save(captionPending=True)
                track_id = insert_track(api, vid, cap, data)
                save(captionId=track_id, captionSha256=hashes["captions"], captionPending=False)

        if cap:
            def serving(rows):
                for track in rows:
                    sn = track["snippet"]
                    if track["id"] == state.get("captionId") and sn["name"] == cap["name"]:
                        require(sn["status"] != "failed", "Caption processing failed.")
                        return sn["status"] == "serving" and not sn["isDraft"]
                return False
            poll(lambda: tracks(api, vid, cap), serving, "Caption track not confirmed.", 40)

        acknowledged = state.get("syntheticAck") if state.get("metadataDigest") == digest else None
        if mode == "apply" and (plan.get("snippet") or plan.get("status")):
            row = read()
            ready(row)
            if not matches(row, plan, acknowledged):
                result = update_parts(api, row, plan)
                acknowledged = result.get("status", {}).get("containsSyntheticMedia")
                if ("containsSyntheticMedia" in plan.get("status", {}) and acknowledged is None
                        and plan.get("snippet")):
                    current = read()
                    ready(current)
                    result = update_parts(api, current, {"status": plan["status"]})
                    acknowledged = result.get("status", {}).get("containsSyntheticMedia")
                save(metadataDigest=digest, syntheticAck=acknowledged)
        row = poll(read, lambda r: matches(r, plan, acknowledged),
                   "Metadata or thumbnail not confirmed. Inspect before retrying.")
        if mode == "apply":
            require(ready(row), "Processing not confirmed.")
            if when and not row["status"].get("publishAt"):
                future(when)
                update_parts(api, row, {"status": {**plan.get("status", {}), "privacyStatus": "private",
                                                   "publishAt": when}})
        if when:
            def confirmed(r):
                slot = r["status"].get("publishAt")
                return (r["status"]["privacyStatus"] == "private" and slot and instant(slot) == instant(when)
                        and matches(r, plan, acknowledged))
            row = poll(read, confirmed, "Schedule unconfirmed. Read back before retrying.")
        result = dict(channelId=channel, videoId=vid, title=row["snippet"]["title"],
                      privacy=row["status"]["privacyStatus"], publishAt=row["status"].get("publishAt"),
                      hasCustomThumbnail=row["contentDetails"].get("hasCustomThumbnail"),
                      syntheticReadback=row["status"].get("containsSyntheticMedia"),
                      syntheticWriteAck=acknowledged, captionId=state.get("captionId"),
                      sha256=hashes, digest=digest, verifiedAt=datetime.now(timezone.utc).isoformat())
        if mode == "apply":
            save(videoId=vid, channelId=channel, verification=result, unlisted=False)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--plan", action="store_true", help="Validate and hash files offline.")
    modes.add_argument("--check", action="store_true", help="Check account, target and recent uploads without posting.")
    modes.add_argument("--verify", action="store_true", help="Read back the requested settings without posting.")
    modes.add_argument("--apply", metavar="DIGEST", help="Apply the approved plan matching this digest.")
    modes.add_argument("--unlist", metavar="DIGEST",
                       help="Hold the scheduled video unlisted for a comment and related links until --apply.")
    args = parser.parse_args()
    try:
        prepared = prepare(args.manifest.resolve())
        plan, _, hashes, digest = prepared
        if args.plan:
            result = dict(plan=plan, sha256=hashes, digest=digest)
        else:
            for approved in (args.apply, args.unlist):
                require(approved in (None, digest), "Approval digest mismatch. Review the current files and plan.")
            mode = ("verify" if args.verify else "check" if args.check
                    else "apply" if args.unlist is None else "unlist")
            result = run(prepared, mode, default_base_dir(), publishing_token())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except YouTubeError as error:
        print(error, file=sys.stderr)
    except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"Publication interrupted ({type(error).__name__}). Check inputs and saved state.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
