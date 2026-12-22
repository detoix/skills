"""Shared noninteractive OAuth and YouTube Data API requests."""

import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from youtube_analytics_pull import default_base_dir


SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_URL = "https://www.googleapis.com/youtube/v3/"


class YouTubeError(Exception):
    """Report a failure without including credentials or raw response bodies."""


def request_json(url, *, label, data=None, headers=None, method=None):
    try:
        with urlopen(Request(url, data=data, headers=headers or {}, method=method), timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        reason = None
        try:
            payload = json.load(error).get("error")
            if isinstance(payload, dict):
                reasons = payload.get("errors", [])
                reason = reasons[0].get("reason") if reasons else payload.get("status")
            elif isinstance(payload, str):
                reason = payload
        except ValueError:
            pass
        detail = f", {reason}" if isinstance(reason, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,60}", reason) else ""
        raise YouTubeError(f"{label}: HTTP {error.code}{detail}") from None
    except (URLError, TimeoutError, ValueError):
        raise YouTubeError(f"{label}: no usable response from Google.") from None


def saved_access_token(paths):
    failures = []
    for path in paths:
        try:
            token = json.loads(path.read_text(encoding="utf-8"))
            scopes = token.get("scopes", [])
            if isinstance(scopes, str):
                scopes = scopes.split()
            if SCOPE not in scopes:
                failures.append(f"{path.name}: missing youtube.force-ssl scope")
                continue
            fields = {key: token[key] for key in ("client_id", "client_secret", "refresh_token")}
            fields["grant_type"] = "refresh_token"
            response = request_json(TOKEN_URL, label=f"OAuth ({path.name})", data=urlencode(fields).encode())
            return response["access_token"]
        except FileNotFoundError:
            failures.append(f"{path.name}: not found")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            failures.append(f"{path.name}: unreadable or incomplete OAuth credentials")
        except YouTubeError as error:
            failures.append(str(error))
    raise YouTubeError("Saved publishing authorization unavailable. " + "; ".join(failures))


def publishing_token(token_path=None):
    secrets = default_base_dir() / "secrets"
    return saved_access_token([token_path] if token_path else [
        secrets / "youtube_manage_token.json", secrets / "youtube_token.json",
    ])


def youtube(access_token, resource, query, body=None, *, method=None, media=None, mime=None):
    headers = {"Authorization": f"Bearer {access_token}"}
    base = API_URL
    if media is not None:
        base = "https://www.googleapis.com/upload/youtube/v3/"
        headers["Content-Type"] = mime
        data = media
    elif body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode()
    else:
        data = None
    return request_json(base + resource + "?" + urlencode(query), label=resource,
                        data=data, headers=headers, method=method)


def owned_channel(get, expected):
    channels = get("channels", dict(part="contentDetails", mine="true")).get("items", [])
    if [c["id"] for c in channels] != [expected]:
        raise YouTubeError("Account mismatch. Select the matching authorization directory.")
    return channels[0]
