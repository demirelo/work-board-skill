"""Read one page per poll. Persist a cursor only after its events reach SQLite."""

import html
import json
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import intake, store


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class ProviderError(ValueError):
    def __init__(self, message, status=0, retry_after=120):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def request(url, token="", params=None, form=None, body=None):
    if params:
        url += "?" + urlencode(params, doseq=True)
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    payload = urlencode(form).encode() if form else None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode()
    req = Request(url, data=payload, headers=headers)
    try:
        with build_opener(NoRedirect()).open(req, timeout=25) as response:
            return json.load(response)
    except HTTPError as exc:
        retry = exc.headers.get("Retry-After", "")
        raise ProviderError(
            f"Provider returned HTTP {exc.code}. Check access and source settings.",
            exc.code,
            int(retry) if retry.isdigit() else 120,
        ) from None
    except URLError:
        raise ProviderError("Cannot reach the provider. Check the network connection.") from None


def google_token(prefix="WORKBOARD_GOOGLE"):
    refresh = os.environ.get(prefix + "_REFRESH_TOKEN")
    if refresh:
        form = dict(
            refresh_token=refresh,
            grant_type="refresh_token",
            client_id=os.environ.get(prefix + "_CLIENT_ID", ""),
            client_secret=os.environ.get(prefix + "_CLIENT_SECRET", ""),
        )
        return request("https://oauth2.googleapis.com/token", form=form)["access_token"]
    token = os.environ.get(prefix + "_TOKEN")
    if not token:
        raise ProviderError("Provide a Google OAuth token to this process.")
    return token


def gmail_page(query, cursor):
    token = google_token()
    base = "https://gmail.googleapis.com/gmail/v1/users/me"
    account = request(base + "/profile", token)["emailAddress"]
    window = f"after:{cursor['start']} before:{cursor['end'] + 1}"
    params = dict(q=query + " " + window, maxResults=50)
    if cursor.get("page"):
        params["pageToken"] = cursor["page"]
    page = request(base + "/messages", token, params)

    def events():
        for item in page.get("messages", []):
            mid = item["id"]
            msg = request(
                base + "/messages/" + quote(mid, safe=""),
                token,
                dict(
                    format="metadata", metadataHeaders=["From", "Reply-To", "Subject", "Message-ID"]
                ),
            )
            headers = {
                h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])
            }
            yield dict(
                source="Email",
                eventId=account + "/" + mid,
                title=headers.get("subject") or "Email",
                body=html.unescape(msg.get("snippet", "")),
                sender=headers.get("from", ""),
                destination=headers.get("reply-to") or headers.get("from", ""),
                thread=account + "/" + msg["threadId"],
                link="https://mail.google.com/mail/?"
                + urlencode({"authuser": account})
                + "#all/"
                + quote(msg["threadId"], safe=""),
            )

    return events(), page.get("nextPageToken")


def slack_page(channel, cursor):
    token = os.environ.get("WORKBOARD_SLACK_TOKEN")
    if not token:
        raise ProviderError("Provide a Slack token to this process.")

    def slack(method, params=None):
        data = request("https://slack.com/api/" + method, token, params)
        if not data.get("ok"):
            raise ProviderError("Slack read failed: " + str(data.get("error", "unknown error")))
        return data

    team = slack("auth.test")["team_id"]
    params = dict(
        channel=channel, oldest=cursor["start"], latest=cursor["end"], limit=15, inclusive="true"
    )
    if cursor.get("page"):
        params["cursor"] = cursor["page"]
    page = slack("conversations.history", params)

    def events():
        for event in page.get("messages", []):
            if not event.get("text", "").strip():
                continue
            yield from intake.adapt_json(
                dict(type="event_callback", team_id=team, event={**event, "channel": channel})
            )

    return events(), page.get("response_metadata", {}).get("next_cursor")


def calendar_page(calendar, cursor):
    token = google_token()
    start = datetime.fromtimestamp(cursor["end"], timezone.utc)
    params = dict(
        timeMin=store.timestamp(start),
        timeMax=store.timestamp(start + timedelta(days=30)),
        singleEvents="true",
        maxResults=250,
        showDeleted="false",
    )
    if cursor.get("page"):
        params["pageToken"] = cursor["page"]
    page = request(
        "https://www.googleapis.com/calendar/v3/calendars/" + quote(calendar, safe="") + "/events",
        token,
        params,
    )

    def events():
        for item in page.get("items", []):
            if item.get("status") == "cancelled" or not any(
                a.get("self") and a.get("responseStatus") == "needsAction"
                for a in item.get("attendees", [])
            ):
                continue
            account = (
                next((a.get("email") for a in item["attendees"] if a.get("self")), None) or calendar
            )
            thread = account + "/" + item["id"]
            when = item.get("start", {})
            title = item.get("summary") or "Calendar invitation"
            yield dict(
                source="Calendar",
                eventId=thread + "/" + str(item.get("sequence", 0)),
                thread=thread,
                title=title,
                body="\n".join(
                    filter(
                        None,
                        [
                            when.get("dateTime") or when.get("date"),
                            item.get("location"),
                            item.get("description", "")[:20000],
                        ],
                    )
                ),
                sender=item.get("organizer", {}).get("email", ""),
                destination=account,
                link=item.get("htmlLink", ""),
                options=["Accept invitation", "Decline invitation"],
            )

    return events(), page.get("nextPageToken")


PROVIDERS = {"gmail": gmail_page, "slack": slack_page, "calendar": calendar_page}


def poll(db, name, target, project, owner, runner):
    key = store.digest([name, target, project])
    row = db.execute("SELECT value FROM cursors WHERE key=?", (key,)).fetchone()
    cursor = json.loads(row[0]) if row else {}
    current = int(time.time())
    if not cursor.get("page"):
        cursor = dict(start=max(0, cursor.get("end", current - 86400) - 120), end=current)
    try:
        events, next_page = PROVIDERS[name](target, cursor)
        result = intake.consume(db, events, project, owner, runner, provider=name)
    except ProviderError as exc:
        if cursor.get("page") and exc.status in (400, 410):
            # Restart this window from its lower bound when a provider expires a cursor.
            db.execute(
                "INSERT OR REPLACE INTO cursors VALUES (?,?)",
                (key, json.dumps({"end": cursor["start"]})),
            )
        raise
    cursor["page"] = next_page or ""
    db.execute("INSERT OR REPLACE INTO cursors VALUES (?,?)", (key, json.dumps(cursor)))
    return result
