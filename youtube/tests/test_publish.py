"""Offline channel, upload recovery, scheduling and media checks."""
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import youtube_publish as pub
import youtube_upload as transfer
from youtube_client import YouTubeError

CHANNEL = "UC" + "a" * 22
VIDEO = "v" * 11
WHEN = "2099-01-02T16:00:00Z"


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = dict(channelId=CHANNEL, video="take.mp4", notifySubscribers=False,
                         thumbnail="art.jpg", captions=dict(language="pl", name="Polski", file="track.srt"),
                         snippet=dict(title="New", description="Description", categoryId="27", tags=["one"]),
                         status=dict(selfDeclaredMadeForKids=False, containsSyntheticMedia=True),
                         publishAt="2099-01-02T17:00:00+01:00")
        for name in ("take.mp4", "art.jpg", "track.srt"):
            (self.root / name).write_bytes(name.encode())
        self.path = self.root / "plan.json"
        self.row = dict(id=VIDEO, snippet=dict(channelId=CHANNEL, title="Old", categoryId="22",
                                                defaultLanguage="pl", publishedAt="read only"),
                        localizations={"pl": {"title": "Old"}, "de": {"title": "Keep"}},
                        status=dict(uploadStatus="processed", privacyStatus="private", embeddable=False),
                        contentDetails=dict(hasCustomThumbnail=False))
        self.writes = []
        self.queue = []
        self.captions = []
        for obj, name, effect in ((pub, "youtube", self.api), (pub.time, "sleep", lambda _: None)):
            mock = patch.object(obj, name, side_effect=effect)
            mock.start()
            self.addCleanup(mock.stop)

    def prepare(self):
        self.path.write_text(json.dumps(self.plan))
        return pub.prepare(self.path)

    def execute(self, mode="apply"):
        return pub.run(self.prepare(), mode, self.root / "channel", "dummy")

    def api(self, token, resource, query, body=None, **kw):
        if resource == "channels":
            return dict(items=[dict(id=CHANNEL, contentDetails=dict(relatedPlaylists=dict(uploads="list")))])
        if resource == "playlistItems":
            return dict(items=[dict(contentDetails=dict(videoId=i["id"])) for i in self.queue])
        if resource == "videos" and not body:
            rows = [self.row] if query["id"] == VIDEO else self.queue
            return dict(items=copy.deepcopy(rows))
        if resource == "captions" and "media" not in kw:
            return dict(items=self.captions)
        self.writes.append((resource, body))
        if resource == "videos":
            self.assertEqual(kw["method"], "PUT")
            self.assertEqual(body["id"], VIDEO)
            for part in query["part"].split(","):
                self.row[part].update(body[part])
                if part == "status" and "publishAt" not in body[part]:
                    self.row[part].pop("publishAt", None)
            return body
        if resource == "thumbnails/set":
            self.assertEqual(kw["media"], b"art.jpg")
            self.row["contentDetails"]["hasCustomThumbnail"] = True
            return dict(items=[{}])
        if resource == "captions":
            self.assertIn(b"track.srt", kw["media"])
            self.captions.append(dict(id="track", snippet=dict(language="pl", name="Polski",
                                                               status="serving", isDraft=False)))
            return dict(id="track")
        self.fail(resource)

    def test_check_upload_schedule_and_resume(self):
        with patch.object(pub, "upload", return_value=VIDEO) as upload:
            self.assertEqual(self.execute("check")["action"], "upload privately")
            self.assertFalse(self.writes)
            upload.assert_not_called()
            receipt = self.execute()
            self.assertEqual(receipt["publishAt"], WHEN)
            self.assertEqual(receipt["captionId"], "track")
            self.assertTrue(receipt["hasCustomThumbnail"])
            self.assertEqual(self.row["localizations"]["de"]["title"], "Keep")
            self.assertEqual(self.row["localizations"]["pl"]["title"], "New")
            self.assertEqual([k for k, _ in self.writes], ["thumbnails/set", "captions", "videos", "videos"])
            self.assertNotIn("publishedAt", self.writes[-2][1]["snippet"])
            self.assertNotIn("publishAt", self.writes[-2][1]["status"])
            self.assertFalse(self.writes[-1][1]["status"]["embeddable"])
            self.assertNotIn("uploadStatus", self.writes[-1][1]["status"])
            self.assertNotIn("snippet", self.writes[-1][1])
            self.execute()
            self.execute("verify")
            self.assertEqual(len(self.writes), 4)
            upload.assert_called_once()

    def test_unlist_for_links_and_restore_schedule(self):
        with patch.object(pub, "upload", return_value=VIDEO):
            with self.assertRaisesRegex(YouTubeError, "No recorded upload"):
                self.execute("unlist")
            self.execute()
        self.writes.clear()
        self.execute("unlist")
        self.execute("unlist")
        self.assertEqual(self.row["status"]["privacyStatus"], "unlisted")
        (_, body), = self.writes
        self.assertTrue(body["status"]["containsSyntheticMedia"])
        self.assertNotIn("publishAt", body["status"])
        with self.assertRaisesRegex(YouTubeError, "private video"):
            self.execute("verify")
        self.assertEqual(self.execute("check")["currentPrivacy"], "unlisted")
        self.assertEqual(self.execute()["publishAt"], WHEN)
        self.assertEqual([k for k, _ in self.writes], ["videos", "videos"])
        self.assertEqual(self.writes[-1][1]["status"], {**body["status"], "privacyStatus": "private", "publishAt": WHEN})
        self.execute("verify")
        # Only this tool's own window may be closed again.
        self.row["status"]["privacyStatus"] = "unlisted"
        with self.assertRaisesRegex(YouTubeError, "private video"):
            self.execute()

    def test_unlist_needs_a_schedule_and_time_to_restore_it(self):
        self.plan = dict(channelId=CHANNEL, videoId=VIDEO, publishAt=WHEN)
        with self.assertRaisesRegex(YouTubeError, "scheduled"):
            self.execute("unlist")
        soon = (datetime.now(timezone.utc) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.plan["publishAt"] = self.row["status"]["publishAt"] = soon
        with self.assertRaisesRegex(YouTubeError, "Too close"):
            self.execute("unlist")
        self.assertFalse(self.writes)

    def test_thumbnail_only_preserves_schedule_and_metadata(self):
        self.plan = dict(channelId=CHANNEL, videoId=VIDEO, thumbnail="art.jpg")
        self.row["status"]["publishAt"] = WHEN
        self.assertEqual(self.execute()["publishAt"], WHEN)
        self.assertEqual(self.writes, [("thumbnails/set", None)])
        (self.root / "art.jpg").write_bytes(b"other")
        with self.assertRaisesRegex(YouTubeError, "receipt"):
            self.execute("verify")

    def test_wrong_channel_video_or_schedule_stops_before_writing(self):
        self.plan = dict(channelId=CHANNEL, videoId=VIDEO, publishAt=WHEN, thumbnail="art.jpg")
        for key, value in (("privacyStatus", "public"), ("publishAt", "2098-01-01T00:00:00Z")):
            with patch.dict(self.row["status"], {key: value}), self.assertRaises(YouTubeError):
                self.execute()
        with patch.dict(self.row["snippet"], channelId="other"), self.assertRaises(YouTubeError):
            self.execute()
        with patch.dict(self.plan, channelId="UC" + "b" * 22), self.assertRaises(YouTubeError):
            self.execute()
        self.assertFalse(self.writes)

    def test_existing_manual_caption_is_not_overwritten(self):
        self.plan = dict(channelId=CHANNEL, videoId=VIDEO, captions=self.plan["captions"], thumbnail="art.jpg")
        self.captions.append(dict(id="other", snippet=dict(language="pl")))
        with self.assertRaisesRegex(YouTubeError, "Manual captions"):
            self.execute()
        self.assertFalse(self.writes)

    def test_duplicate_title_or_conflicting_slot_blocks_upload(self):
        self.queue = [dict(id="other", snippet=dict(channelId=CHANNEL, title="New"), status={})]
        with patch.object(pub, "upload") as upload:
            with self.assertRaisesRegex(YouTubeError, "Matching"):
                self.execute()
            self.queue[0]["snippet"]["title"] = "Other"
            self.queue[0]["status"]["publishAt"] = WHEN
            with self.assertRaisesRegex(YouTubeError, "slot"):
                self.execute()
            upload.assert_not_called()

    def test_unconfirmed_thumbnail_prevents_scheduling(self):
        self.plan = dict(channelId=CHANNEL, videoId=VIDEO, publishAt=WHEN, thumbnail="art.jpg")
        with patch.object(pub, "matches", return_value=False), self.assertRaisesRegex(YouTubeError, "not confirmed"):
            self.execute()
        self.assertNotIn("publishAt", self.row["status"])

    def test_invalid_or_stale_plan(self):
        for changes in (dict(publishAt="2099-01-01T10:00:00"), dict(videoId=VIDEO),
                        dict(status={}), dict(privacyStatus="public"), dict(notifySubscribers="false")):
            with patch.dict(self.plan, changes), self.assertRaises(YouTubeError):
                self.prepare()
        with patch.dict(self.plan, publishAt="2000-01-01T00:00:00Z"), self.assertRaises(YouTubeError):
            self.execute()
        digest = self.prepare()[3]
        (self.root / "art.jpg").write_bytes(b"changed")
        for option in ("--apply", "--unlist"):
            for stale in (digest, ""):
                with patch.object(sys, "argv", ["publish", str(self.path), option, stale]), \
                        patch.object(pub, "publishing_token") as token, patch.object(pub, "run") as run, \
                        patch("builtins.print"):
                    self.assertEqual(pub.main(), 1)
                    run.assert_not_called()

    def test_changed_during_transfer_stays_private_on_retry(self):
        def changed(token, source, *args):
            source.write_bytes(b"changed")
            return VIDEO

        with patch.object(pub, "upload", side_effect=changed) as upload:
            with self.assertRaisesRegex(YouTubeError, "Source changed"):
                self.execute()
            (self.root / "take.mp4").write_bytes(b"take.mp4")
            with self.assertRaisesRegex(YouTubeError, "unverified"):
                self.execute()
            upload.assert_called_once()
        self.assertFalse(self.writes)

    def test_acknowledged_disclosure_can_be_absent_from_readback(self):
        self.plan = dict(channelId=CHANNEL, videoId=VIDEO, status={"containsSyntheticMedia": True})
        def without_readback(*args, **kwargs):
            result = self.api(*args, **kwargs)
            self.row["status"].pop("containsSyntheticMedia", None)
            return result
        with patch.object(pub, "youtube", side_effect=without_readback):
            result = self.execute()
        self.assertTrue(result["syntheticWriteAck"])
        self.assertIsNone(result["syntheticReadback"])

    def test_interrupted_upload_resumes_using_range_without_reinsertion(self):
        plan, files, _, digest = self.prepare()
        session = self.root / "secrets/session.json"
        start = (200, {"location": "https://www.googleapis.com/upload/test"}, b"")
        partial = (308, {"range": "bytes=0-2"}, b"")
        done = (201, {}, json.dumps(self.row).encode())
        args = ("dummy", files["video"], plan, digest, session)
        with patch.object(transfer, "request", side_effect=[start, (308, {}, b""), (401, {}, b"")]):
            with self.assertRaisesRegex(YouTubeError, "401"):
                transfer.upload(*args)
        with patch.object(transfer, "request", side_effect=[partial, TimeoutError(), partial, done]) as raw:
            with self.assertRaisesRegex(YouTubeError, "different plan"):
                transfer.upload(*args[:3], "changed", session)
            self.assertEqual(transfer.upload(*args), VIDEO)
            self.assertEqual([c.args[1] for c in raw.call_args_list], ["PUT"] * 4)
            self.assertEqual(raw.call_args.args[3], b"e.mp4")
            self.assertEqual(raw.call_args.args[4]["Content-Range"], "bytes 3-7/8")

    def test_upload_rejects_untrusted_session_host(self):
        with self.assertRaises(YouTubeError):
            transfer.request("dummy", "PUT", "https://example.org/upload", b"", {})
