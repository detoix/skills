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
