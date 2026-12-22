#!/usr/bin/env python3
"""Renew the analytics and publishing grant for one known YouTube channel."""

import argparse
import logging
import os
from pathlib import Path
import shutil
import tempfile

from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from youtube_analytics_pull import SCOPES, default_base_dir, save_credentials

REQUIRED = [*SCOPES, "https://www.googleapis.com/auth/youtube.force-ssl",
            "https://www.googleapis.com/auth/youtube.upload"]


def verify_grant(creds):
    if not creds.refresh_token or not set(REQUIRED).issubset(creds.granted_scopes or []):
        raise SystemExit("Google did not grant all requested permissions and offline access. Nothing saved.")


def save_grant(directory, serialized):
    """Stage both tokens before replacing either, then undo a partial update on error."""
    directory.mkdir(parents=True, exist_ok=True)
    manage = (directory / "youtube_manage_token.json").resolve()
    analytics = (directory / "youtube_token.json").resolve()
    with tempfile.TemporaryDirectory(dir=directory, prefix=".youtube-renew-") as tmp:
        staged = Path(tmp)
        backup = staged / "previous.json"
        save_credentials(staged / "manage.json", serialized)
        save_credentials(staged / "analytics.json", serialized)
        if manage.exists():
            shutil.copy2(manage, backup)
        os.replace(staged / "manage.json", manage)
        try:
            os.replace(staged / "analytics.json", analytics)
        except BaseException:
            if backup.exists():
                os.replace(backup, manage)
            else:
                manage.unlink(missing_ok=True)
            raise


def renew(client, directory, channel_id):
    flow = InstalledAppFlow.from_client_secrets_file(
        str(client), REQUIRED, autogenerate_code_verifier=True
    )
    creds = flow.run_local_server(
        host="127.0.0.1", port=0, access_type="offline", prompt="consent select_account",
        timeout_seconds=600, authorization_prompt_message="Sign in to Google and grant all YouTube permissions.",
        success_message="Response received. Return to Codex for verification.",
    )
    verify_grant(creds)
    creds.refresh(Request())
    verify_grant(creds)
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    channels = youtube.channels().list(part="snippet", mine=True).execute().get("items", [])
    if [channel["id"] for channel in channels] != [channel_id]:
        raise SystemExit("The selected channel does not match the expected channel. Nothing saved.")
    save_grant(directory, creds.to_json())
    print("Analytics and publishing access verified for", channels[0]["snippet"]["title"])
    print("Both authorizations saved in", directory)


def main():
    directory = default_base_dir() / "secrets"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel-id", required=True)
    parser.add_argument("--client-secrets", type=Path, default=directory / "youtube_oauth_client.json")
    args = parser.parse_args()
    client = args.client_secrets.expanduser()
    if not client.is_file():
        parser.error("Provide the location of the existing OAuth Desktop app client with --client-secrets.")
    logging.disable(logging.CRITICAL)
    try:
        renew(client, directory, args.channel_id)
    except Exception as exc:
        # OAuth exceptions can include credentials or callback parameters.
        raise SystemExit(f"Could not complete renewal ({type(exc).__name__}). Check consent and retry.") from None


if __name__ == "__main__":
    main()
