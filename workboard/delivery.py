"""Deliver only an explicit, frozen reply. Check the account and thread before sending."""

import base64
import os
import re
from email.message import EmailMessage
from email.policy import SMTP
from urllib.parse import quote

from .connections import google_token, request


def send_gmail(packet):
    token = google_token("WORKBOARD_REPLY_GOOGLE")
    base = "https://gmail.googleapis.com/gmail/v1/users/me"
    account = request(base + "/profile", token)["emailAddress"]
    prefix = account + "/"
    if not packet["eventId"].startswith(prefix):
        raise ValueError("The signed-in Gmail account differs from the approved account.")
    mid = packet["eventId"][len(prefix) :]
    source = request(
        base + "/messages/" + quote(mid, safe=""),
        token,
        dict(
            format="metadata",
            metadataHeaders=["From", "Reply-To", "Subject", "Message-ID", "References"],
        ),
    )
    headers = {h["name"].lower(): h["value"] for h in source["payload"]["headers"]}
    address = headers.get("reply-to") or headers.get("from")
    if (
        packet["thread"] != prefix + source["threadId"]
        or not address
        or packet["destination"] != address.strip()
    ):
        raise ValueError("The Gmail destination or thread changed.")
    msg = EmailMessage(policy=SMTP)
    msg["To"], msg["From"] = packet["destination"], account
    subject = headers.get("subject", "")
    msg["Subject"] = subject if subject.lower().startswith("re:") else "Re: " + subject
    msg["Message-ID"] = "<" + packet["key"] + "@workboard.invalid>"
    if headers.get("message-id"):
        msg["In-Reply-To"] = headers["message-id"]
        msg["References"] = (headers.get("references", "") + " " + headers["message-id"]).strip()
    msg.set_content(packet["draft"])
    result = request(
        base + "/messages/send",
        token,
        body=dict(
            threadId=source["threadId"], raw=base64.urlsafe_b64encode(msg.as_bytes()).decode()
        ),
    )
    return "Sent Gmail reply " + result["id"]


def send_slack(packet):
    token = os.environ.get("WORKBOARD_REPLY_SLACK_TOKEN")
    if not token:
        raise ValueError("Provide a Slack reply token to this process.")
    team, _, channel = packet["destination"].partition("/")
    identity = request("https://slack.com/api/auth.test", token)
    if (
        not identity.get("ok")
        or team != identity.get("team_id")
        or not re.fullmatch(r"[A-Z0-9]+", channel)
    ):
        raise ValueError("The Slack workspace or channel differs from the approval.")
    if not re.fullmatch(r"\d+\.\d+", packet["thread"]) or not packet["eventId"].startswith(
        team + "/" + channel + "/"
    ):
        raise ValueError("The Slack thread differs from the approval.")
    result = request(
        "https://slack.com/api/chat.postMessage",
        token,
        body=dict(
            channel=channel,
            thread_ts=packet["thread"],
            text=packet["draft"],
            client_msg_id=packet["approvalId"],
            unfurl_links=False,
            unfurl_media=False,
            mrkdwn=False,
            parse="none",
        ),
    )
    if not result.get("ok"):
        raise ValueError(
            "Slack did not confirm delivery: " + str(result.get("error", "unknown error"))
        )
    return "Sent Slack reply " + result["ts"]


def send(packet):
    if packet.get("delivery") != "reply" or not packet.get("draft"):
        raise ValueError("This handoff does not authorize a reply.")
    sender = {"gmail": send_gmail, "slack": send_slack}.get(packet.get("provider"))
    if not sender:
        raise ValueError("No reply adapter for this source.")
    return {"key": packet["key"], "outcome": sender(packet)}
