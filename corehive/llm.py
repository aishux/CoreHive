"""Thin wrapper around Gemini (google-genai SDK).

Auth, in order of preference:
  1. Vertex AI  — set GOOGLE_CLOUD_PROJECT (+ optional GOOGLE_CLOUD_LOCATION)
                  and authenticate with `gcloud auth application-default login`
                  (on a GCE VM the attached service account is used automatically).
  2. Gemini API — set GEMINI_API_KEY (from aistudio.google.com).

Two entry points:
  - structured(): forces the model to return JSON matching a schema
                  (Gemini native structured output)
  - generate():   plain text generation for synthesis / drafting

Both raise LLMUnavailable when unconfigured or the call fails, so callers can
fall back to heuristics and the demo never hard-crashes.
"""

import json
import logging

from corehive import config

log = logging.getLogger("corehive.llm")

_client = None


class LLMUnavailable(Exception):
    pass


def _get_client():
    global _client
    if _client is None:
        from google import genai

        if config.GOOGLE_CLOUD_PROJECT:
            _client = genai.Client(
                vertexai=True,
                project=config.GOOGLE_CLOUD_PROJECT,
                location=config.GOOGLE_CLOUD_LOCATION,
            )
        elif config.GEMINI_API_KEY:
            _client = genai.Client(api_key=config.GEMINI_API_KEY)
        else:
            raise LLMUnavailable(
                "set GOOGLE_CLOUD_PROJECT (Vertex AI) or GEMINI_API_KEY"
            )
    return _client


def structured(system, user_text, schema, tool_name="submit_result", model=None):
    """One LLM call that must return JSON matching `schema`.

    (`tool_name` is kept for call-site compatibility; Gemini's native
    structured output doesn't need it.)
    """
    try:
        from google.genai import types

        client = _get_client()
        resp = client.models.generate_content(
            model=model or config.TRIAGE_MODEL,
            contents=user_text,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=schema,
                max_output_tokens=1024,
            ),
        )
        text = resp.text
        if not text:
            raise LLMUnavailable("model returned an empty response")
        return json.loads(text)
    except LLMUnavailable:
        raise
    except Exception as e:  # noqa: BLE001 - degrade gracefully, log the cause
        log.warning("LLM structured call failed: %s", e)
        raise LLMUnavailable(str(e)) from e


def generate(system, user_text, model=None, max_tokens=4096):
    """Plain text generation (synthesis, summaries, outreach drafts)."""
    try:
        from google.genai import types

        client = _get_client()
        resp = client.models.generate_content(
            model=model or config.SYNTH_MODEL,
            contents=user_text,
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=max_tokens,
            ),
        )
        text = (resp.text or "").strip()
        if not text:
            raise LLMUnavailable("model returned an empty response")
        return text
    except LLMUnavailable:
        raise
    except Exception as e:  # noqa: BLE001
        log.warning("LLM generate call failed: %s", e)
        raise LLMUnavailable(str(e)) from e
