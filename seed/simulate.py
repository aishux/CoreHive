"""Simulate a few real agent interactions AFTER seeding, so the board and the
web dashboard show lifelike activity (matches made + one urgent escalation),
not just a list of open items.

Runs the SAME pipeline the live agent uses. Posts anchor messages as personas,
then lets Matching + Synthesis act (threaded replies, matched items, one
escalation to #urgent-alerts).

Run AFTER seeding and after ~60-90s so Slack search has indexed the seeds:
    python seed/simulate.py
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slack_sdk import WebClient

from corehive import config
from corehive.agents import graph
from corehive.slack import util

PERSONAS = {
    "dana": ("Dana Kim", "https://randomuser.me/api/portraits/women/17.jpg"),
    "jordan": ("Jordan Riley", "https://randomuser.me/api/portraits/men/32.jpg"),
    "leon": ("Leon Carter", "https://randomuser.me/api/portraits/men/52.jpg"),
}


def post_as(client, channel_id, who, text):
    name, icon = PERSONAS[who]
    return client.chat_postMessage(channel=channel_id, text=text,
                                   username=name, icon_url=icon)


def run(client, channel_name, who, text, forced="need"):
    ch = util.resolve_channel(client, channel_name)
    util.ensure_in_channel(client, ch)
    anchor = post_as(client, ch, who, text)
    time.sleep(1)
    result = graph.run_pipeline(client, text, channel_id=ch,
                                message_ts=anchor["ts"], channel_name=channel_name,
                                author=who, forced_intent=forced)
    print(f"  {channel_name}: {text[:55]}... -> {result}")
    return result


def main():
    client = WebClient(token=config.SLACK_BOT_TOKEN)

    print("Simulating matched needs (creates 'matches made')...")
    run(client, "help-needed", "leon",
        "We are opening an overflow shelter in Dayton OH tonight and need warm "
        "blankets and about 10 cots. Can anyone spare some?")
    run(client, "help-needed", "jordan",
        "A family of five who lost their home in the 5th Street fire needs "
        "temporary housing in Springfield IL for about two weeks.")

    print("Simulating an urgent, unmatched need (creates an escalation)...")
    # Shorten the escalation window just for this simulated run.
    config.ESCALATION_WINDOW_SECONDS = 3
    from corehive.agents import synthesis
    synthesis.config.ESCALATION_WINDOW_SECONDS = 3
    run(client, "help-needed", "dana",
        "URGENT: we need a wheelchair accessible van in Boise ID today to get "
        "someone to a dialysis appointment. No leads yet, please help.")
    print("  waiting for the escalation timer...")
    time.sleep(6)

    print("Done. Give Slack a moment, then check #board and #urgent-alerts.")


if __name__ == "__main__":
    main()
