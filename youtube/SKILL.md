---
name: youtube
description: Use the official YouTube APIs to publish approved comments on your own channel videos, analyze viewing metrics, impressions, and CTR, export channel data, or renew read/write OAuth access for analytics, uploads and edits, or set up reach reporting.
---

# YouTube

Use the bundled API scripts for YouTube comments and analytics. Start routine work with saved OAuth credentials. When Google rejects the saved grant, immediately ask the user to sign in to Google to renew both analytics and publishing access. Follow the renewal procedure below.

## Paths and runtime

Resolve `scripts/` relative to this skill's directory, not the conversation's working directory. Run the examples below from that directory using an available Python interpreter (`python` or `python3`). If a virtual environment is used, select its interpreter for the current operating system; do not assume a particular username, drive, checkout location, or installed environment.

The export script resolves storage independently of the skill's installation location:

- Base directory: `Path.home() / ".youtube"` by default; override with `YOUTUBE_ANALYTICS_HOME`.
- OAuth client: `<base>/secrets/youtube_oauth_client.json`.
- Saved analytics authorization: `<base>/secrets/youtube_token.json`.
- Saved publishing authorization: `<base>/secrets/youtube_manage_token.json`.
- Exports: `<base>/data/`.
- Downloaded reach report cache: `<base>/reporting/<authorized-channel>/<report-type>/`.

`Path.home()` resolves the current user's home on Windows, macOS, and Linux. `--client-secrets`, `--token`, and `--output-dir` override their individual paths; `~` is expanded. Use `--reach-cache-dir` in the main exporter or `--cache-dir` in the reach-only exporter to override cached report storage. A custom `YOUTUBE_ANALYTICS_HOME` should be an absolute path so scheduled runs do not depend on their working directory.

Keep machine-specific paths and account/channel identifiers in local runtime configuration, never in this skill's instructions or source.

## Authorization

Use saved credentials first and pass `--no-browser-login` on routine analytics and reach calls. For missing credentials, insufficient saved YouTube scopes or a rejected refresh (`invalid_grant`, expired or revoked token), **ask the user to sign in to Google immediately**. This applies even when the current request is only for statistics. A Google Cloud project in Testing may need fresh consent every seven days. Do not switch to YouTube Studio or request just the analytics scopes as a workaround. A network failure, API quota limit or disabled API calls for troubleshooting that specific failure.

### Renew analytics and publishing together

1. Tell the user why sign-in is needed, which channel to select and that all four YouTube permissions are needed for analytics, reading, uploading and editing. In an interactive session with authorization to renew, open the sign-in flow below and wait for the user to grant access. If the user has already requested renewal, proceed directly. For unattended work, notify the user to complete renewal interactively. Never request a password or code in chat.
2. Use the existing Desktop app client. Obtain the expected channel ID from trusted project records or a previous verified report. If the client file is missing, ask for its location. Use the skill's Python environment with dependencies from `scripts/requirements.txt`.

```text
python scripts/youtube_renew.py --channel-id "<expected-channel-id>"
```

3. The helper opens Google's consent screen and verifies the grant, an offline refresh and the selected channel before saving the two private credential files. If consent is incomplete, cancelled or for another channel, keep the old files and explain how to retry. Do not loop consent prompts.
4. Resume the original API task after successful verification. For a write with an uncertain outcome, recheck the remote state before retrying. Renewing credentials never authorizes publishing or editing content by itself.

Do not infer that an OAuth login includes all channels managed by a Google account. To identify the channel(s) exposed by the current authorization, use YouTube Data API `channels.list(part="snippet", mine=True)` with the same credentials. `--channel-id` selects a report target; it does not grant access to another channel.

Keep OAuth client JSON, saved tokens, and analytics private and outside version control. If storage is inside a repository, verify ignore rules cover those exact paths before writing. Restrict local secret files to the current user where supported. Never display, paste, log, commit, or send credentials to unrelated services. Use Google credentials only in the intended OAuth/API exchange; the user enters passwords and verification codes directly in Google.

The combined renewal covers all four scopes. Analytics and reach use the first two.

- `https://www.googleapis.com/auth/yt-analytics.readonly`
- `https://www.googleapis.com/auth/youtube.readonly`
- `https://www.googleapis.com/auth/youtube.force-ssl`
- `https://www.googleapis.com/auth/youtube.upload`

## Publish an approved comment

Use `scripts/youtube_comment.py` for top-level comments under videos on the authenticated channel. Confirm the target video and use the exact user-approved text. Run `--check` when preflight or a read-only recheck is needed. Use `--publish` after the user authorizes posting. The script checks the video's owner and looks for a matching comment before submitting a single request.

```text
python scripts/youtube_comment.py --check --video-id VIDEO_ID --text "Approved comment text"
python scripts/youtube_comment.py --publish --video-id VIDEO_ID --text "Approved comment text"
```

The script uses the saved publishing token first and also checks the analytics token if it contains `youtube.force-ssl`. `--token` selects a specific saved authorization. The script refreshes in memory and has no interactive login mode. If both saved credentials fail because of OAuth, follow the combined sign-in procedure above, then recheck for a matching comment before retrying an approved publication.

A `published` or `already_public` result includes the direct link to the public comment. If YouTube accepted the POST without confirming visibility, report that state and use `--check` for verification. After a connection failure during POST, check for the existing comment before considering another submission.

Official reference: [YouTube Data API commentThreads.insert](https://developers.google.com/youtube/data/reference/rest/v3/commentThreads/insert).

## Export and analyze

With existing authorization, export the most recent 30 days:

```text
python scripts/youtube_analytics_pull.py --no-browser-login
```

For sign-in, follow [Renew analytics and publishing together](#renew-analytics-and-publishing-together) before rerunning this export.

Useful options:

- `--start-date YYYY-MM-DD` and `--end-date today`: reporting period.
- `--channel-id <authorized-channel-id>`: report target; defaults to `MINE`.
- `--metrics <csv>`: override the Analytics metrics.
- `--skip-metadata` or `--skip-supplemental`: omit those API reports.
- `--skip-reach`: omit thumbnail reach reports.
- `--create-reach-job`: one-time setup of the selected reach report type if no active job exists; subsequent runs reuse it.
- `--reach-report-type channel_reach_combined_a1`: request reach broken down by traffic source and device instead of the default basic report.
- `--no-browser-login`: run with existing authorization only.
- `--output-dir "<export-directory>"`: write exports elsewhere.

Default outputs include `analytics_by_video.csv`, `analytics_by_day.csv`, `video_metadata.csv`, supplemental CSVs, and `manifest.json` in the resolved export directory. Reach outputs are `reach_daily.csv`, `reach_by_video.csv`, and `reach_manifest.json`. The main manifest records `analytics_available_through` and the separate reach status; the requested end date is not proof that all days have been processed. Generate a local report using those resolved paths:

```text
python scripts/youtube_growth_report.py --analytics-csv "<export-directory>/analytics_by_video.csv" --metadata-csv "<export-directory>/video_metadata.csv"
```

## Thumbnail impressions and CTR

Reporting API must be enabled in the same Google Cloud project as the existing OAuth client. The scripts use `channel_reach_basic_a1` (daily channel/video impressions and CTR) by default. `channel_reach_combined_a1` adds traffic source and device dimensions. Each report type needs its own job; do not add their totals together.

When the user requests Reporting/CTR setup, configure generation once with `--create-reach-job` in the main exporter, or run the reach-only script:

```text
python scripts/youtube_reach_pull.py --create-job --no-browser-login
```

Pass `--token` when using a non-default existing authorization. The reach-only script also accepts `--start-date`, `--end-date`, `--output-dir`, `--cache-dir`, and `--report-type`. Omit `--create-job` for later read-only retrievals. Creating a job instructs YouTube to generate that report daily; it does not publish content or set up local scheduled exports or notifications. Routine analytics reads do not create jobs automatically.

The exporter verifies the authorization's channel, reuses active jobs by report type, follows pagination, caches downloads by report ID, and selects the newest report for each period. Backfills replace prior data, including header-only replacements; rerunning does not append duplicate totals. CSV dates, not UTC request boundaries, determine inclusion in the requested interval.

Read `reach_manifest.json` before interpreting the CSVs:

- `ok`: rows are available; check `available_dates` and per-video coverage before comparing with viewing metrics.
- `job_missing`: report generation has not been configured.
- `pending`: a job exists, but no reports currently cover the requested period. Initial reports can take up to 48 hours; the preceding 30 days of history normally arrive within a couple of days.
- `api_disabled`: enable Reporting API in the existing project; do not treat this as a need for additional scopes.
- `insufficient_scope`: check for an existing token with `yt-analytics.readonly` and report if none is usable.
- `channel_mismatch`, `error`, or `no_data_in_period`: inspect the recorded message and coverage. These do not establish zero impressions.

Unavailable/error exports contain headers without fabricated zero rows. Raw downloaded reports retain Google's fields and numeric values. Exported daily dates use ISO format. Per-video CTR is weighted by impressions and stays on the API's native numeric scale, with no automatic guessing between a fraction and a percent. Missing CTR stays blank; never calculate it as total video views divided by impressions, since not all views originate from counted impressions.

For growth advice, compare CTR with impression counts over matching periods and sources. Separate public view totals from delayed processed analytics; use engaged-playback counts when assessing the sample behind average view duration. Distinguish measured findings from editorial hypotheses and avoid causal diagnoses from a handful of plays.

Official references: [Reporting authorization](https://developers.google.com/youtube/reporting/guides/authorization), [reach report types](https://developers.google.com/youtube/reporting/v1/reports/channel_reports#reach-reports), and [report generation, history, and backfills](https://developers.google.com/youtube/reporting/v1/reports).

Schedule recurring exports only when requested and after noninteractive token refresh works. Use the current host's scheduler or available automation tools, an explicit interpreter/script location resolved on that host, and the same configured storage paths. Scheduled runs must not require browser consent.
