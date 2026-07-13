"""Test the email setup WITHOUT Slack — sends one test email to yourself.

    python scripts/test_email.py                 # sends to SMTP_USER
    python scripts/test_email.py you@example.com # sends to a specific address

If this works, the ✉️ button in Slack will work too.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from corehive import config, emailer

if not config.email_configured():
    sys.exit("❌ SMTP not configured. Fill in SMTP_HOST, SMTP_USER and "
             "SMTP_PASS in .env (see SETUP_GUIDE.md step 5.5).")

to_addr = sys.argv[1] if len(sys.argv) > 1 else config.SMTP_USER
print(f"Sending a test email to {to_addr} via {config.SMTP_HOST}…")
try:
    emailer.send_email(
        to_addr,
        "CoreHive test email 🐝",
        "Hello!\n\nThis is a test email from CoreHive. If you can read this, "
        "the email setup works and the Slack send button will work too.\n",
    )
except Exception as e:  # noqa: BLE001
    sys.exit(f"❌ Sending failed: {e}\n"
             "Common causes: SMTP_PASS is your normal password instead of an "
             "App Password; 2-Step Verification not enabled; typo in SMTP_USER.")
print("✅ Sent! Check the inbox (and the spam folder, the first time).")
