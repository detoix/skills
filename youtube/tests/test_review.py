from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from youtube_review import YouTubeError, inspect, unanswered


class ReviewTests(unittest.TestCase):
    def test_owner(self):
        def get(resource, params):
            self.assertEqual(resource, "channels")
            return {"items": [{"id": "other"}]}
        with self.assertRaises(YouTubeError):
            inspect(get, "target", [])

    def test_pins_are_additional_to_recent_uploads_even_with_unordered_results(self):
        recent = [f"recent{i}" for i in range(12)]
        pins = [f"old{i}" for i in range(12)] + ["recent1", "missing"]
        playlist = recent + ["other", "scheduled", "failed", "old1"]

        def get(resource, params):
            if resource == "channels":
                return dict(items=[dict(id="owner", contentDetails=dict(relatedPlaylists=dict(uploads="p")))])
            if resource == "playlistItems":
                return dict(items=[dict(contentDetails=dict(videoId=i)) for i in playlist])
            if resource == "videos":
                rows = []
                for i in reversed(params["id"].split(",")):
                    if i == "missing":
                        continue
                    status = dict(privacyStatus="public")
                    if i == "scheduled":
                        status.update(privacyStatus="private", publishAt="2030-01-01T12:00:00Z")
                    if i == "failed":
                        status.update(uploadStatus="failed")
                    rows.append(dict(id=i, snippet=dict(channelId="owner", title=i), status=status))
                return dict(items=rows)
            self.assertEqual(resource, "commentThreads")
            return dict(items=[])

        report = inspect(get, "owner", pins)
        ids = [row["id"] for row in report["videos"]]
        self.assertEqual(ids[:12], recent)
        self.assertCountEqual(ids[12:], pins[:12] + ["scheduled", "failed"])
        self.assertEqual(report["missing"], ["missing"])
        self.assertEqual(report["scanned"], 27)
        self.assertTrue(report["complete"])

    def test_followup(self):
        def msg(n, author):
            return dict(id=str(n), snippet=dict(textDisplay="test", authorChannelId=dict(value=author),
                        publishedAt=f"2020-01-01T00:00:0{n}Z"))
        thread = dict(snippet=dict(topLevelComment=msg(1, "viewer"), totalReplyCount=2))
        def get(resource, params):
            if resource == "commentThreads":
                return dict(items=[thread])
            return dict(items=[msg(2, "owner"), msg(3, last)])
        last = "owner"
        self.assertEqual(unanswered(get, "owner"), ([], True))
        last = "viewer"
        self.assertEqual(unanswered(get, "owner")[0][0]["id"], "3")
