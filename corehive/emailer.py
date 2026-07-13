"""Outgoing email — used ONLY by the human-gated outreach flow.

Hard rules, enforced here and in the UI:
  - one recipient per send, typed by a human in a review modal
  - a human clicks Send every time; there is no automatic or bulk path
"""

import logging
import smtplib
from email.message import EmailMessage

from corehive import config

log = logging.getLogger("corehive.email")


class EmailNotConfigured(Exception):
    pass


def send_email(to_addr, subject, body):
    """Send one plain-text email to ONE address. Raises on any failure."""
    if not config.email_configured():
        raise EmailNotConfigured(
            "Email is not set up. Add SMTP_HOST, SMTP_USER and SMTP_PASS "
            "to .env (see SETUP_GUIDE)."
        )
    if "," in to_addr or ";" in to_addr:
        raise ValueError("One recipient only — no bulk sending.")

    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM or config.SMTP_USER
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as server:
        server.starttls()
        server.login(config.SMTP_USER, config.SMTP_PASS)
        server.send_message(msg)
    log.info("email sent to %s (subject: %s)", to_addr, subject[:60])
