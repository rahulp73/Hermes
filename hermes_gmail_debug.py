"""
hermes_gmail_debug.py

Fully automatic — finds a real email from your inbox and tries to create a draft.
No manual config needed. Just run:

    uv run python hermes_gmail_debug.py
"""

import base64
import json
import os
import sys
from email.mime.text import MIMEText

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]
TOKEN_PATH = "token.json"


def separator(title):
    print(f"\n{'─'*60}")
    print(f"  {title}")
    print('─'*60)


# ── STEP 1: Check token file ──────────────────────────────────────────────────
separator("STEP 1: Token file")
if not os.path.exists(TOKEN_PATH):
    print(f"  ✗ token.json not found in current directory: {os.getcwd()}")
    print("    → Make sure you are running this from your project root")
    sys.exit(1)

with open(TOKEN_PATH) as f:
    raw = json.load(f)
print(f"  ✓ token.json found. Fields: {list(raw.keys())}")

if not raw.get("refresh_token"):
    print("  ✗ No refresh_token in token.json!")
    print("    → Delete token.json and re-run OAuth with access_type='offline'")
    sys.exit(1)
print("  ✓ refresh_token present")


# ── STEP 2: Load and refresh credentials ─────────────────────────────────────
separator("STEP 2: Credentials")
creds = Credentials.from_authorized_user_file(TOKEN_PATH, GMAIL_SCOPES)
print(f"  valid: {creds.valid}  |  expired: {creds.expired}")

missing_scopes = set(GMAIL_SCOPES) - set(creds.scopes or [])
if missing_scopes:
    print(f"  ✗ Token is missing required scopes: {missing_scopes}")
    print("    → Delete token.json and re-authenticate to get these scopes")
    sys.exit(1)
print("  ✓ All required scopes present")

if creds.expired:
    print("  ⚠ Token expired — refreshing...")
    creds.refresh(Request())
    with open(TOKEN_PATH, "w") as f:
        f.write(creds.to_json())
    print("  ✓ Token refreshed and saved")
else:
    print("  ✓ Token is valid")


# ── STEP 3: Build service ─────────────────────────────────────────────────────
separator("STEP 3: Gmail API connection")
service = build("gmail", "v1", credentials=creds)
try:
    service.users().labels().list(userId="me").execute()
    print("  ✓ Gmail API reachable")
except HttpError as e:
    print(f"  ✗ Gmail API failed: {e.status_code} — {e.reason}")
    sys.exit(1)


# ── STEP 4: Auto-find a real email from inbox ─────────────────────────────────
separator("STEP 4: Finding a real email from your inbox")
try:
    result = service.users().messages().list(
        userId="me",
        labelIds=["INBOX"],
        maxResults=5,
        q="from:(*) -from:no-reply -from:noreply"
    ).execute()
    messages = result.get("messages", [])
except HttpError as e:
    print(f"  ✗ Could not list messages: {e}")
    sys.exit(1)

if not messages:
    print("  ✗ No messages found in inbox")
    sys.exit(1)

test_email_id = None
test_sender = None
test_subject = None
thread_id = None
message_id_header = None

for candidate in messages:
    msg_id = candidate["id"]
    try:
        msg = service.users().messages().get(
            userId="me",
            id=msg_id,
            format="metadata",
            metadataHeaders=["From", "Subject", "Message-ID"]
        ).execute()
    except HttpError:
        continue

    headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
    sender  = headers.get("from", "")
    subject = headers.get("subject", "(no subject)")
    mid     = headers.get("message-id", "")

    if any(x in sender.lower() for x in ["no-reply", "noreply", "mailer", "notifications", "alert"]):
        continue

    test_email_id     = msg_id
    test_sender       = sender
    test_subject      = subject
    thread_id         = msg.get("threadId")
    message_id_header = mid
    break

if not test_email_id:
    print("  ✗ Could not find a suitable non-automated email in inbox")
    sys.exit(1)

print(f"  ✓ Found email:")
print(f"    ID:      {test_email_id}")
print(f"    From:    {test_sender}")
print(f"    Subject: {test_subject}")
print(f"    Thread:  {thread_id}")


# ── STEP 5: Build MIME draft ──────────────────────────────────────────────────
separator("STEP 5: Building MIME message")

if "<" in test_sender and ">" in test_sender:
    to_email = test_sender.split("<")[1].split(">")[0].strip()
else:
    to_email = test_sender.strip()

reply_subject = test_subject if test_subject.lower().startswith("re:") else f"Re: {test_subject}"
draft_body    = "This is a test draft created by hermes_gmail_debug.py — safe to delete."

mime_msg = MIMEText(draft_body, "plain", "utf-8")
mime_msg["to"]      = to_email
mime_msg["subject"] = reply_subject
if message_id_header:
    mime_msg["In-Reply-To"] = message_id_header
    mime_msg["References"]  = message_id_header

raw_mime = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode("utf-8")
print(f"  ✓ MIME built — To: {to_email}  Subject: {reply_subject}")


# ── STEP 6: Create the draft ──────────────────────────────────────────────────
separator("STEP 6: Creating Gmail draft")

payload = {"message": {"raw": raw_mime, "threadId": thread_id}}

try:
    draft = service.users().drafts().create(userId="me", body=payload).execute()
except HttpError as e:
    print(f"  ✗ drafts.create() failed: {e.status_code} — {e.reason}")
    if e.status_code == 403:
        print("    → 403 = missing gmail.compose scope.")
        print("      Delete token.json and re-authenticate.")
    elif e.status_code == 400:
        print("    → 400 = bad MIME or threadId.")
    sys.exit(1)

draft_id = draft.get("id")
print(f"  ✓ Draft created! Draft ID: {draft_id}")


# ── RESULT ────────────────────────────────────────────────────────────────────
separator("RESULT")
print("  ✓ All 6 steps passed.")
print()
print(f"  → Check Gmail Drafts: https://mail.google.com/mail/u/0/#drafts")
print(f"    Look for subject: {reply_subject}")
print()
print("  The Gmail API layer works. If Hermes still shows no drafts,")
print("  Apollo is passing wrong values to the tool.")
print("  Check CrewAI verbose logs for the exact tool call JSON.")