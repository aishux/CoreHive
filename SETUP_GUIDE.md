# CoreHive — Complete Setup Guide (Beginner-Friendly)

Follow these steps in order. Nothing here assumes prior Slack-app experience.
Total time: roughly 45–60 minutes.

---

## Step 0 — What you need before starting

| Thing | Where to get it | Cost |
|---|---|---|
| Python 3.10+ | You have 3.12 ✅ (`python3 --version`) | free |
| A Slack developer sandbox | You already have one: `https://app.slack.com/client/E0BGPV4533L` ✅ | free |
| Gemini access | **Option A:** a Google Cloud project with Vertex AI (you have gcloud ✅) — **Option B:** a free Gemini API key from https://aistudio.google.com | Vertex: pennies for the demo · AI Studio key: free tier |

> **If you ever need a fresh sandbox:** join the Slack Developer Program at
> https://api.slack.com/developer-program/join and provision a sandbox with the
> hackathon event code **`SABC-7X2K-M9PL-4QFN`** (case-sensitive, from the
> hackathon FAQ). You must use an event-code sandbox to qualify for submission —
> verify yours was created with it; if not, create a new one with the code.

---

## Step 1 — Create the Slack app (2 minutes, no clicking through scopes)

1. Open https://api.slack.com/apps and click **Create New App**.
2. Choose **From a manifest**.
3. Pick your **sandbox workspace** in the dropdown.
4. Select the **JSON** tab, delete the placeholder, and paste the entire
   contents of [`manifest.json`](manifest.json) from this repo.
5. Click **Next → Create**.

The manifest pre-configures everything: bot user, all OAuth scopes, event
subscriptions, the `/corehive` slash command, Socket Mode, and the AI
assistant pane.

> **If the manifest is rejected** with an error about `assistant_view`:
> remove that whole `"assistant_view": {...}` block from the JSON, create the
> app, then go to **Agents & AI Apps** in the left sidebar of your app settings
> and toggle it on manually (re-add the description and suggested prompts there).

## Step 2 — Get your two Slack tokens

**Bot token (`xoxb-…`):**
1. In your app settings, left sidebar → **Install App**.
2. Click **Install to <workspace>** → **Allow**.
3. Copy the **Bot User OAuth Token**. 

**App-level token (`xapp-…`)** — this is what makes Socket Mode work with no
public server:
1. Left sidebar → **Basic Information** → scroll to **App-Level Tokens**.
2. **Generate Token and Scopes** → name it `socket` → **Add Scope** →
   `connections:write` → **Generate**.
3. Copy the token.

**User token (`xoxp-…`)** — this is what makes *passive* matching work.
Slack's Real-Time Search API only accepts bot-token calls when the message
@mentions the app (that's when Slack attaches an `action_token`). A user token
searches without any action token, so CoreHive can match plain channel
messages too:
1. On the same **Install App** page, below the bot token, copy the
   **User OAuth Token** (`xoxp-…`). It exists because the manifest requests
   the `search:read.public` user scope.
2. If you don't see it, your app predates this scope: **App Manifest** →
   paste this repo's current `manifest.json` → **Save Changes** → reinstall
   the app → the User OAuth Token appears.

## Step 3 — Install the project

```bash
cd ~/Desktop/CoreHive
python3 -m venv venv                # (already done if you see a venv/ folder)
source venv/bin/activate
pip install -r requirements.txt
```

## Step 4 — Set up Gemini (Vertex AI) and configure `.env`

**Vertex AI (Option A — what you'll use):** one-time setup in a terminal:

```bash
gcloud auth application-default login          # opens browser, sign in
gcloud services enable aiplatform.googleapis.com --project YOUR_PROJECT_ID
```

That's it — the app picks up these credentials automatically. (Alternative
Option B: skip the above, grab a free key at https://aistudio.google.com and
put it in `GEMINI_API_KEY` instead.)

Then:

```bash
cp .env.example .env
open .env    # or edit in any editor
```

Fill in (everything else can stay at its default):

```
SLACK_BOT_TOKEN=xoxb-…               # from Step 2
SLACK_APP_TOKEN=xapp-…               # from Step 2
SLACK_USER_TOKEN=xoxp-…              # from Step 2 — powers passive search
GOOGLE_CLOUD_PROJECT=your-project-id # Option A (Vertex AI)
# GEMINI_API_KEY=…                   # or Option B — leave project empty then
```

Models default to `gemini-2.5-flash` for triage and `gemini-2.5-pro` for
synthesis; change `TRIAGE_MODEL`/`SYNTH_MODEL` in `.env` if you prefer.

## Step 5 — Create the demo channels in Slack

In your sandbox workspace create these **public** channels
(➕ next to "Channels" → *Create channel*):

| Channel | Purpose |
|---|---|
| `#help-needed` | people post what they **need** |
| `#help-available` | people post what they can **give or lend** — deliberately a *different* channel, that's the demo |
| `#fundraising` | funder talk; CoreHive posts funder checks + email drafts here |
| `#urgent-alerts` | CoreHive posts urgent needs that nobody answered |
| `#board` | home of the live Canvas board |

> **Already created the old channel names?** Just rename them — renaming
> keeps all messages and settings. Click the channel name → **Settings** tab →
> **Edit** next to the name:
> `mutual-aid-requests` → `help-needed` · `community-offers` → `help-available`
> · `coordinator-alerts` → `urgent-alerts` · `corehive-board` → `board`.
> (`fundraising` stays the same.)

Then invite the bot to each channel: open the channel, type `/invite @CoreHive`.
(The bot can also join public channels itself, but inviting explicitly avoids
any surprises.) Also invite it to `#general` — the noise-filtering demo happens
there.

## Step 5.5 — Optional: let CoreHive send the intro email

Fresh funders get a drafted intro email with a **✉️ Review & send email**
button. Clicking it opens a form (recipient, subject, text — all editable);
nothing is sent until a human clicks **Send**, and it always goes to exactly
one address. To enable actual sending with a Gmail account:

1. Turn on **2-Step Verification** for the Google account (required for the
   next step): https://myaccount.google.com/security
2. Create an **App Password**: https://myaccount.google.com/apppasswords →
   name it `corehive` → copy the 16-character password.
3. In `.env`, fill in:
   ```
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USER=your-address@gmail.com
   SMTP_PASS=the-16-char-app-password
   ```
4. Restart app.py, then verify without touching Slack:
   ```bash
   python scripts/test_email.py        # sends a test email to yourself
   ```

Skip this and everything else still works — the button just explains that
email isn't set up yet. For the demo, send the email to *your own* address
and show it arriving in your inbox.

## Step 6 — Start CoreHive (two terminals)

**Terminal 1 — the MCP server** (external data: Grants.gov, ProPublica, NWS):

```bash
cd ~/Desktop/CoreHive && source venv/bin/activate
python mcp_server/server.py
```

**Terminal 2 — the Slack agent:**

```bash
cd ~/Desktop/CoreHive && source venv/bin/activate
python app.py
```

You should see `🐝 CoreHive is up.` and `MCP server OK`.

## Step 7 — Seed the demo history

Seed messages are posted **as five named personas** (Maria Lopez, Sam Okafor,
Priya Shah, Jordan Riley, Dana Kim) with real-looking avatars, so the history
reads like an actual team wrote it. This uses the bot's `chat:write.customize`
scope — a tiny "APP" badge stays next to the name, which is normal and
expected for seeded demo data.

> **If you created your app before this scope was added** (i.e. seeding fails
> with `missing_scope`): app settings → **App Manifest** → paste this repo's
> current `manifest.json` → **Save Changes** → click the banner to
> **reinstall** the app. The bot token normally stays the same; if it changed,
> update `.env`.

With both processes running (or not — seeding works either way):

```bash
source venv/bin/activate
python seed/seed.py --list          # preview what will be posted
python seed/seed.py --all           # post everything
# or pick channels:
python seed/seed.py --channels help-available,fundraising
# messy channels? wipe bot messages + your own messages, then re-seed:
python seed/seed.py --wipe --all
# FULL factory reset (also deletes the Canvas board + local db), then re-seed:
python seed/seed.py --reset --all      # stop app.py first, restart it after
```

This posts 13 realistic messages (offers, old needs, funder history, noise)
across 4 channels. The app **ignores bot-authored messages**, so seeding never
triggers pipelines — but the matching engine finds this history later through
the Real-Time Search API. **Wait ~1–2 minutes after seeding** so Slack search
indexes the messages.

**After seeding, run `/corehive sync` in Slack** (any channel). It reads the
existing history of every channel the bot is in, triages each past message —
from anyone — and puts all needs, offers and funders on the board. Without a
sync, the board only shows things that happen while the app is running.

`--wipe` deletes everything the bot posted **and everything you posted
yourself** in the seed channels (your own messages are removed via your user
token, which needs the `chat:write` user scope from the current
manifest.json). Messages from *other* people can only be deleted by them —
those get skipped and counted. `--reset` is the full factory reset: wipe +
delete the Canvas board + delete `corehive.db`. Stop app.py before a
`--reset` and restart it after.

## Step 8 — How search auth works (nothing to do if you set the user token)

With `SLACK_USER_TOKEN` in `.env` (Step 2), every search path works out of
the box — passive messages, slash commands, the assistant pane. Skip ahead.

Without it, Slack only authorizes bot-token search via an `action_token`,
which arrives **only** on events directed at the app (@mention or DM). In
that mode, trigger matching by mentioning the bot in the message
("URGENT: need insulin near Springfield IL — @CoreHive") instead of relying
on passive listening.

## Step 9 — Run the pre-flight check

```bash
python scripts/smoke_test.py
```

Every line should be ✅. Fix anything ❌ before recording.

## Step 10 — The demo (this is your 3-minute video script)

1. **Setup shot** *(15s)*: show `#help-available` with the seeded insulin
   offer from "weeks ago", then switch to `#help-needed` — a totally
   different channel.
2. **Crisis match** *(45s)*: type in `#help-needed`:
   > URGENT: we need insulin for a displaced family near Springfield IL — their supply was lost in the fire and they are down to their last day. Anyone?

   CoreHive triages it, searches the whole workspace via RTS, and replies in
   thread with the matching offer — **cited with the permalink** — plus live
   NWS weather context for Illinois. It also drops a linked note in the offer's
   thread in `#help-available`. Click the permalink on camera.
3. **The board** *(20s)*: open the Canvas in `#board` — the need shows
   as ✅ Helper found.
4. **Escalation** *(20s)*: type another urgent need that has no offer (e.g.
   "URGENT: need a wheelchair-accessible van in Boise ID today") — after ~90s
   CoreHive escalates to `#urgent-alerts`. (Record this gap away, or set
   `ESCALATION_WINDOW_SECONDS=20` in `.env` for filming.)
5. **Fundraising memory** *(45s)*: in `#fundraising`, type:
   > Just met someone from the Hillman Family Foundation at the gala — should we send them our new proposal?

   CoreHive finds the **April email that got no reply** via RTS (permalink
   cited!), flags prior contact, and pulls the foundation's real 990 record
   from ProPublica via the MCP server — all threaded under your message.
6. **Human-gated email** *(25s)*: run
   `/corehive find-funders emergency health supplies for disaster relief` —
   a fresh funder gets a drafted intro email. Click **✉️ Review & send
   email**, show the editable form, send it to your own address, and show it
   landing in your inbox. One person, one click, by a human.
7. **Noise filter + assistant** *(15s)*: type "thank you all so much ❤️" in
   #general — nothing happens (that's the feature). Open the CoreHive
   assistant pane (✨ icon) and click a suggested prompt.

## Step 10.5 — Keep it running for the judges (recommended)

Judges test entries *after* the deadline. Either keep both processes running
on your Mac through the judging window, or deploy to a tiny Google Cloud VM —
full instructions in **[DEPLOY_GCLOUD.md](DEPLOY_GCLOUD.md)** (~15 min, ~$13/mo,
Vertex AI auth is automatic on the VM). Don't run both at once: two connected
instances would double-reply.

## Step 10.7 — Optional polish: set the app icon (2 min)

Give the Slack app the CoreHive honeycomb logo (nice for judging):
start the web server, open **http://localhost:5001/static/make_icon.html**,
download the 512×512 PNG, then upload it at api.slack.com/apps → your app →
**Basic Information → Display Information → App icon**. The same logo is
already used across the web dashboard. See [WEBSITE_GUIDE.md](WEBSITE_GUIDE.md).

## Step 11 — Give the judges access (required to win!)

Sandboxes are mini Enterprise orgs capped at **8 users** and ship with ~7
placeholder accounts. Free the slots first:

1. Click your **organization name** (top-left, *above* the workspace name).
2. **Tools & Settings → Organization settings**.
3. **People → Members**.
4. **Deactivate** the auto-generated demo accounts.
5. Invite **both** of these as **Member** (not Guest):
   - `slackhack@salesforce.com`
   - `testing@devpost.com`
6. Verify both appear in the member list, and make sure they can see all the
   demo channels (public channels = automatic).

⚠️ This must happen at the **organization** level — removing users from just
the workspace doesn't free capacity.

## Step 12 — Submit on Devpost (deadline: **July 13, 2026, 5:00 pm PDT**)

Checklist (everything pre-written in [SUBMISSION.md](SUBMISSION.md)):
- [ ] Track: **Slack Agent for Good**
- [ ] Text description (copy from SUBMISSION.md)
- [ ] Demo video **under 3 minutes**, uploaded to YouTube (public), showing the
      real app working
- [ ] Architecture diagram (mermaid source in SUBMISSION.md — export at
      https://mermaid.live as PNG)
- [ ] Your sandbox workspace URL on the form
- [ ] Slack **App ID** (app settings → Basic Information → App ID, starts with `A`)
- [ ] Judges invited (Step 11)

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `invalid_auth` on startup | Bot token wrong/expired — reinstall the app (Step 2) and update `.env`. |
| App starts but never sees messages | The bot isn't in the channel — `/invite @CoreHive`. Also confirm Socket Mode is on (it is, via manifest). |
| RTS errors `invalid_action_token` / "no match" on messages that clearly have one | `SLACK_USER_TOKEN` missing from `.env` — see Step 2. Bot-token search only works on @mentions/DMs. |
| RTS returns nothing for seeded content | Wait 1–2 min for search indexing; queries only cover **public** channels (bot-token limitation, by design). |
| `MCP server not reachable` warning | Terminal 1 isn't running — `python mcp_server/server.py`. |
| Canvas not created | Check `#board` exists and the app has `canvases:write` (it does via manifest — reinstall if you edited scopes). |
| Slash command "dispatch_failed" | app.py isn't running, or the app-level token lacks `connections:write`. |
| Seeding fails with `missing_scope` | The install predates the `chat:write.customize` scope — see the note in Step 7 (update manifest, reinstall). |
| Seeded messages show as "CoreHive" not personas | Same cause as above — wipe (`--wipe`) and re-seed after reinstalling. |
| Email button says "not set up" | Fill in the `SMTP_*` values in `.env` (Step 5.5) and restart app.py. |
| Gmail rejects the login | Use an **App Password** (Step 5.5), not your normal Gmail password. |
| Changes to `.env` or code don't take effect | **Restart app.py** — it reads `.env` only at startup. |
| LLM warnings, weird classifications | Gemini not configured — set `GOOGLE_CLOUD_PROJECT` (after `gcloud auth application-default login`) or `GEMINI_API_KEY`. Without it the app falls back to keyword triage, which is much dumber. |
| `PermissionDenied`/`403` from Vertex | Enable the API: `gcloud services enable aiplatform.googleapis.com`, and check your account has the *Vertex AI User* role on the project. |
| Manifest rejected (`assistant_view`) | See the note in Step 1. |
| Rate-limit log lines from RTS | Normal — CoreHive throttles itself to ~10 searches/min per the documented limit. |
