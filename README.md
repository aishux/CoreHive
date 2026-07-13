# 🐝 CoreHive

**A Slack agent for NGOs and mutual-aid networks. Nothing that matters gets
lost across scattered channels.**

Built for the [Slack Agent Builder Challenge](https://slackhack.devpost.com/)
— *Slack Agent for Good* track.

## The problem

In crisis-response and mutual-aid Slack workspaces, the thing someone needs is
often already sitting in another channel — offered weeks ago, by someone the
requester has never met. And in small-NGO fundraising, institutional memory
lives in old messages nobody re-reads: funders get re-discovered, outreach gets
duplicated, warm leads go cold. Nobody has time to manually cross-reference
any of it.

## What CoreHive does

Two products, **one engine**:

- **Crisis coordination** — every message in every channel is auto-triaged.
  A `need` (insulin, cots, a generator) is matched in real time against every
  `offer` the workspace has ever seen — across channels — and both threads get
  linked, with permalinks. Urgent needs with no match escalate to a
  coordinator channel after a configurable window.
- **Fundraising memory** — any funder mention is cross-checked against the
  workspace's entire history ("we emailed them in April, no reply") and
  enriched with live external data: open opportunities from **Grants.gov** and
  public 990 records from **ProPublica Nonprofit Explorer**. New funders get a
  drafted intro email with a review form — a human edits it, enters exactly
  one recipient, and clicks Send. **Never auto-sent, never bulk.**

Both run through the same four-node agent graph:
**classify → search everything the workspace ever said (Real-Time Search API)
→ enrich with outside data (MCP server) → synthesize and post.**

## Required technologies — all three

| Requirement | How CoreHive uses it |
|---|---|
| **Slack AI capabilities** | LLM triage/ranking/synthesis + the native AI-assistant pane with suggested prompts and cited Q&A over the workspace |
| **MCP server integration** | A dedicated MCP server (`mcp_server/server.py`, streamable HTTP) exposing Grants.gov, ProPublica, and National Weather Service tools; the agent consumes them as an MCP client |
| **Real-Time Search API** | `assistant.search.context` is the shared matching/memory engine — one `search_workspace()` function powers both the crisis path and the funding path |

## Architecture

```mermaid
flowchart TD
    A[Any Slack message\n passive listener / slash command / @mention] --> T[Triage agent\nLLM classification -> need / offer / funding_lead / noise]
    T -->|noise, status_update| X[stop - stay silent]
    T -->|need / offer| M[Matching agent\nshared search_workspace via\nReal-Time Search API]
    T -->|funding_lead| M
    M -->|need with location| D1[Discovery agent - MCP\nNWS weather alerts]
    M -->|funding lead| D2[Discovery agent - MCP\nGrants.gov + ProPublica]
    D1 --> S[Synthesis agent]
    D2 --> S
    M --> S
    S --> R1[Threaded replies linking\nboth sides, permalink-cited]
    S --> R2[Canvas board:\nneeds/offers + funder pipeline]
    S --> R3[Coordinator escalation\nfor unmatched urgent needs]
    S --> R4[Outreach draft\nhuman-gated, never auto-sent]
```

## Repo layout

```
app.py                     entry point (Bolt + Socket Mode)
manifest.json              Slack app manifest — creates the app in one paste
corehive/
  agents/
    graph.py               the pipeline orchestrator (the agent graph)
    triage.py              LLM classification (+ keyword fallback)
    matching.py            the shared RTS engine: search_workspace()
    discovery.py           external context via the MCP client
    synthesis.py           replies, canvas, escalations, outreach drafts
  slack/
    listeners.py           events, /corehive, assistant pane, reactions
    blocks.py              Block Kit builders (every claim permalink-cited)
    canvas.py              the live CoreHive board (Canvas API)
    util.py                channel lookup / permalinks
  mcp_client.py            MCP client (streamable HTTP)
  llm.py                   Gemini wrapper — Vertex AI or API key (structured + freeform)
  store.py                 SQLite store for items + metadata
  config.py                env config
mcp_server/server.py       the CoreHive MCP server (Grants.gov / ProPublica / NWS)
web/                       dashboard site: live KPIs, admin logins, and the
                           Gemini Live voice agent (see WEBSITE_GUIDE.md)
seed/seed_data.json        demo scenario messages
seed/seed.py               posts seed history to chosen channels
scripts/smoke_test.py      pre-demo health check
SETUP_GUIDE.md             step-by-step setup (start here!)
DEPLOY_GCLOUD.md           optional: keep it running on a GCE VM for judging
SUBMISSION.md              Devpost submission text + video script + diagram
```

## Quickstart

Full beginner walkthrough in **[SETUP_GUIDE.md](SETUP_GUIDE.md)**. Short version:

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in SLACK_BOT_TOKEN, SLACK_APP_TOKEN, GOOGLE_CLOUD_PROJECT
gcloud auth application-default login   # Vertex AI auth (or set GEMINI_API_KEY instead)
python mcp_server/server.py # terminal 1
python app.py               # terminal 2
python seed/seed.py --all   # seed demo history
python scripts/smoke_test.py
```

## Design principles (the non-negotiables)

- **Every claim is cited.** Anything sourced from workspace search carries its
  Slack permalink. No unsourced "I found a match."
- **No bulk outreach, ever.** Drafts are per-funder; the email form accepts
  one recipient and sends only when a human clicks Send.
- **One shared engine.** `search_workspace()` is genuinely shared between the
  crisis and funding paths — that's the technical story, not two bolted-together bots.
- **RTS data is not stored.** Search results are used transiently for matching
  and citation, per the API's data-usage terms; only CoreHive's own
  classifications and permalinks persist.
- **Degrades gracefully.** LLM down → keyword triage. MCP server down →
  matching still works. It never hard-crashes mid-demo.
