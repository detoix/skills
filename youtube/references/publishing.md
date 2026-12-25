# YouTube publication

Keep each JSON plan next to the project's files, outside this repository. Resolve paths from that JSON file. Set `YOUTUBE_ANALYTICS_HOME` to the selected channel's private directory. Use a real channel ID and a future ISO 8601 timestamp with the correct local offset.

```json
{
  "channelId": "CHANNEL_ID",
  "video": "episode.mp4",
  "notifySubscribers": true,
  "snippet": {
    "title": "Example episode",
    "description": "Episode description",
    "categoryId": "27",
    "tags": ["education"],
    "defaultLanguage": "en",
    "defaultAudioLanguage": "en"
  },
  "status": {
    "selfDeclaredMadeForKids": false,
    "containsSyntheticMedia": true
  },
  "thumbnail": "cover.jpg",
  "captions": {"file": "episode.srt", "language": "en", "name": "English"},
  "publishAt": "2030-07-14T17:00:00+02:00"
}
```

- For each new MP4, specify title, category ID, audience, synthetic media disclosure and subscriber notification choice. Check these per video. Omit `publishAt` to keep the upload private. Thumbnail (JPEG/PNG) and subtitles (SRT/VTT) are optional.
- To edit an existing video, replace `video` with `videoId`, remove `notifySubscribers` and include only the changes. For example, use just `channelId`, `videoId` and `thumbnail` to replace a cover. A schedule needs a private video with no conflicting time. Existing manual tracks are preserved.
- Use one plan per Short. Verify each result before proceeding. Check the selected video's ID, existing time, missing queue items and any warnings. The duplicate and slot check covers up to 500 uploads.

Run from the skill directory with the same plan each time.

```sh
python scripts/youtube_publish.py "$PLAN" --plan
python scripts/youtube_publish.py "$PLAN" --check
# After explicit approval of the preview and the exact assets
python scripts/youtube_publish.py "$PLAN" --apply "$DIGEST"
python scripts/youtube_publish.py "$PLAN" --verify
```

A comment and the related link of a Short need a public or unlisted video. Add them right after scheduling, with the Studio tabs open beforehand.

```sh
python scripts/youtube_publish.py "$PLAN" --unlist "$DIGEST"
# Post the approved comment, set the related video in Studio
python scripts/youtube_publish.py "$PLAN" --apply "$DIGEST"
python scripts/youtube_publish.py "$PLAN" --verify
```

`--unlist` accepts a scheduled video at least 15 minutes before its time. `--apply` makes it private again with the planned time. Until then the premiere is off, so close the window within a few minutes. The comment and the links stay hidden until the premiere. Pin a comment once the video is public.

`--plan` is offline. `--check` reads YouTube and returns a digest of the plan and file contents. A digest identifies a version. Only the user grants approval. Recheck any changed plan or asset. `--verify` reads back the planned state while the original files remain available. After the scheduled time, check visibility with `youtube_review.py --pin` and the channel ID.

Uploads start private. The script checks processing, requested media and metadata before setting a new time. An accepted thumbnail and `hasCustomThumbnail` confirm API state. Check the displayed image separately when needed, especially for Shorts. Report synthetic media acknowledgment separately if independent readback is missing.

Save the successful JSON result alongside the project. Keep the private working receipts under `$YOUTUBE_ANALYTICS_HOME/publishing` and upload sessions under `secrets`. Never share a session URL. After interruption inspect the queue and receipt before resuming the same approved plan. If the result is ambiguous, reconcile the video or track ID first. Never start a second upload to resolve an uncertain result.
