"""Comment and reply routing without contacting YouTube."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import youtube_comment as comments


class CommentTests(unittest.TestCase):
    def setUp(self):
        self.video = "v" * 11
        self.argv = ["comment", "--video-id", self.video, "--text", "Hello", "--channel-id", "owner"]
        self.target = dict(id="root", snippet={"videoId": self.video})
        self.reply = dict(id="reply", snippet=dict(videoId=self.video, parentId="root", textOriginal="Hello",
                                                   authorChannelId=dict(value="owner"), moderationStatus="published"))
        self.existing = []
        self.posts = []

    def api(self, token, resource, query, body=None):
        if resource == "channels":
            return dict(items=[dict(id="owner", snippet=dict(title="Test"))])
        if resource == "videos":
            return dict(items=[dict(snippet=dict(channelId="owner", title="Video"))])
        if body:
            self.posts.append((resource, body))
            return self.reply if resource == "comments" else self.thread
        if query.get("id") == "root":
            return dict(items=[self.target])
        if query.get("id") == "reply":
            return dict(items=[self.reply])
        if query.get("id") == "thread":
            return dict(items=[self.thread])
        return dict(items=self.existing)

    def call(self, *args):
        with patch.object(sys, "argv", self.argv + list(args)), patch.object(comments, "youtube", self.api), \
                patch.object(comments, "publishing_token", return_value="dummy"), patch("builtins.print"):
            return comments.main()

    def test_check_and_reply_once(self):
        self.assertEqual(self.call("--check", "--parent-id", "root"), 0)
        self.assertFalse(self.posts)
        self.assertEqual(self.call("--publish", "--parent-id", "root"), 0)
        self.existing = [self.reply]
        self.assertEqual(self.call("--publish", "--parent-id", "root"), 0)
        self.assertEqual(self.posts, [("comments", {"snippet": {"parentId": "root", "textOriginal": "Hello"}})])

    def test_no_reply_to_another_video_or_nested_comment(self):
        for fields in (dict(videoId="other"), dict(parentId="ancestor")):
            with patch.dict(self.target["snippet"], fields):
                self.assertEqual(self.call("--publish", "--parent-id", "root"), 1)
        self.assertFalse(self.posts)

    def test_top_level_post_still_uses_comment_threads(self):
        del self.reply["snippet"]["parentId"]
        self.thread = dict(id="thread", snippet=dict(videoId=self.video, topLevelComment=self.reply, isPublic=True))
        self.assertEqual(self.call("--publish"), 0)
        self.assertEqual(self.posts[0][0], "commentThreads")
        self.assertEqual(self.posts[0][1]["snippet"]["videoId"], self.video)
