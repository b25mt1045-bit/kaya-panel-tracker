"""Model client used by every specialist.

* Provider: Gemini (default, free tier) or Claude, chosen by PANEL_TRACKER_PROVIDER.
* Structured extraction: the model must return JSON matching a Pydantic model.
* Every call is metered (tokens, latency, USD) into ``RunStats``.
* Responses are cached on disk by request hash, so re-running the same inputs
  is free and repeatable (demo + eval) and stays inside free-tier limits.
  Delete ``.cache/llm`` to force fresh calls.
* A refusal, a failed parse or an API error never becomes an answer: the caller
  gets ``None`` and must hand that question to a person.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
from contextlib import contextmanager
import json
import os
import sys
import time
from pathlib import Path
from typing import TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel

from .docs import Document
from .schema import RunStats

load_dotenv()

PROVIDER = os.getenv("PANEL_TRACKER_PROVIDER", "gemini")
_DEFAULTS = {
    # 2.5 is closed to new keys; 3.8-flash stalls/503s on the free tier; 3.5-flash answers in seconds
    "gemini": ("gemini-3.5-flash", "gemini-3.5-flash"),
    "anthropic": ("claude-sonnet-5-5", "claude-haiku-5-5"),
}
EXTRACT_MODEL = os.getenv("PANEL_TRACKER_EXTRACT_MODEL", _DEFAULTS[PROVIDER][0])
FAST_MODEL = os.getenv("PANEL_TRACKER_FAST_MODEL", _DEFAULTS[PROVIDER][1])
EFFORT = os.getenv("PANEL_TRACKER_EFFORT", "medium")  # Claude only
TIMEOUT_S = int(os.getenv("PANEL_TRACKER_TIMEOUT_S", "180"))
THINKING = os.getenv("PANEL_TRACKER_THINKING", "low")  # Gemini thinking level; extraction needs little
# Free-tier quota is per model: when one model's quota is used up, try the next one (recorded in run_stats.models).
FALLBACKS = [m for m in os.getenv("PANEL_TRACKER_FALLBACK_MODELS", "gemini-3.6-flash,gemini-3.1-flash-lite").split(",") if m]
CACHE_DIR = Path(os.getenv("PANEL_TRACKER_LLM_CACHE", ".cache/llm"))

# USD per million tokens: (input, output, cache_read).
# shortcut: Gemini is billed $0 on the free tier; put paid-tier prices here to report paid-equivalent cost.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}

M = TypeVar("M", bound=BaseModel)
_client = None


class ConfigError(RuntimeError):
    """Setup problem (e.g. no API key): never retried, never silently turned into 'could not read'."""


def client():
    global _client
    if _client is None:
        if PROVIDER == "gemini":
            from google import genai
            from google.genai import types

            if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
                raise ConfigError("GEMINI_API_KEY is not set. Copy .env.example to .env and paste a free key from "
                                  "https://aistudio.google.com/apikey")

            # reads GEMINI_API_KEY; the timeout stops a stalled free-tier request from hanging a run forever
            _client = genai.Client(http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000))
        else:
            import anthropic

            _client = anthropic.Anthropic()
    return _client


def _record(stats: RunStats, model: str, tin: int, tout: int, tcache: int, ms: int) -> None:
    pin, pout, pcache = PRICES.get(model, (0.0, 0.0, 0.0))
    stats.model_calls += 1
    stats.tokens_in += tin
    stats.tokens_out += tout
    stats.cache_read_tokens += tcache
    stats.cost_usd = round(stats.cost_usd + (tin * pin + tcache * pcache + tout * pout) / 1_000_000, 6)
    stats.latency_ms += ms
    if model not in stats.models:
        stats.models.append(model)


def _call(model: str, system: str | None, parts: list, output_model: type[M], stats: RunStats) -> M | None:
    """One structured call. ``parts`` holds text strings and (bytes, mime) tuples for images."""
    t0 = time.monotonic()
    if PROVIDER == "gemini":
        from google.genai import errors, types

        contents = [p if isinstance(p, str) else types.Part.from_bytes(data=p[0], mime_type=p[1]) for p in parts]
        config = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                             response_schema=output_model, temperature=0,
                                             thinking_config=types.ThinkingConfig(thinking_level=THINKING))
        chain = [model] + [m for m in FALLBACKS if m != model] if PROVIDER == "gemini" else [model]
        resp = None
        for i, m in enumerate(chain):
            for attempt in range(4):
                try:
                    resp = client().models.generate_content(model=m, contents=contents, config=config)
                    model = m
                    break
                except Exception as e:
                    # retry only what is temporary: rate limits, overloads, timeouts, dropped connections
                    transient = (e.code in (429, 500, 503) if isinstance(e, errors.APIError) else
                                 any(k in type(e).__name__ for k in ("Timeout", "Connect", "Protocol")))
                    if not transient:
                        raise
                    quota = "exceeded your current quota" in str(e)
                    if attempt == 3 or (quota and attempt >= 1):
                        print(f"[llm] {m}: giving up ({getattr(e, 'code', type(e).__name__)})"
                              + (f", trying {chain[i + 1]}" if i + 1 < len(chain) else ""), file=sys.stderr, flush=True)
                        break
                    wait = min(60, 5 * 2 ** attempt)
                    print(f"[llm] {m}: {getattr(e, 'code', type(e).__name__)}; retry in {wait}s", file=sys.stderr, flush=True)
                    time.sleep(wait)
            if resp is not None:
                break
        if resp is None:
            raise RuntimeError("all Gemini models failed or are out of quota")
        u = resp.usage_metadata
        _record(stats, model, u.prompt_token_count or 0, u.candidates_token_count or 0,
                u.cached_content_token_count or 0, int((time.monotonic() - t0) * 1000))
        try:
            return resp.parsed if isinstance(resp.parsed, output_model) else None
        except Exception:
            return None

    content = [{"type": "text", "text": p} if isinstance(p, str) else {"type": "image", "source": {
        "type": "base64", "media_type": p[1], "data": base64.standard_b64encode(p[0]).decode()}} for p in parts]
    kwargs = {"system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]} if system else {}
    resp = client().messages.parse(model=model, max_tokens=16000, output_config={"effort": EFFORT},
                                   messages=[{"role": "user", "content": content}], output_format=output_model, **kwargs)
    u = resp.usage
    _record(stats, model, u.input_tokens + (u.cache_creation_input_tokens or 0), u.output_tokens,
            u.cache_read_input_tokens or 0, int((time.monotonic() - t0) * 1000))
    return None if resp.stop_reason == "refusal" else resp.parsed_output


class CacheMiss(Exception):
    """Raised in cache-only mode when an answer would need a live model call."""


_CACHE_ONLY = contextvars.ContextVar("panel_tracker_cache_only", default=False)


@contextmanager
def cache_only():
    """Answer only from saved results: overviews must never wait on the model or use up quota."""
    token = _CACHE_ONLY.set(True)
    try:
        yield
    finally:
        _CACHE_ONLY.reset(token)


def _cached_call(key_payload: dict, output_model: type[M], call) -> M | None:
    key = hashlib.sha256(json.dumps(key_payload, sort_keys=True, default=str).encode()).hexdigest()
    cache_file = CACHE_DIR / f"{key}.json"
    if cache_file.exists():
        out = json.loads(cache_file.read_text(encoding="utf-8"))["output"]
        return output_model.model_validate(out) if out is not None else None
    if _CACHE_ONLY.get():
        raise CacheMiss(key)
    out = call()
    if out is not None:  # never cache a failure, or one outage would stick forever
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps({"output": out.model_dump()}), encoding="utf-8")
    return out


def _safe(stats: RunStats, fn):
    """API errors become None (handed to a person), with the error named in run stats."""
    try:
        return fn()
    except ConfigError:
        raise
    except Exception as e:
        note = f"llm_error:{type(e).__name__}"
        if note not in stats.models:
            stats.models.append(note)
        return None


SYSTEM_RULES = """You extract facts from construction procurement documents for an automated checker.
Rules you must follow:
- Use only what is written in the documents provided. Never infer, assume or invent values, IDs, vendors, products, model numbers or dates.
- For every value you return, give the file, the page number shown in the '=== file | page N ===' marker, and a short verbatim quote (copied exactly, 3-200 characters) that contains the value.
- If a value is not stated, return null for it and do not quote anything.
- If the text is ambiguous or illegible, say so in the notes field instead of guessing.
"""


def extract(output_model: type[M], instruction: str, docs: list[Document], stats: RunStats,
            model: str | None = None) -> M | None:
    """Run one structured extraction over ``docs``. Returns None on refusal or failure."""
    if not docs:  # asked to read nothing, the model once invented a whole PO
        return None
    model = model or EXTRACT_MODEL
    doc_text = "\n\n".join(d.as_prompt_text() for d in docs)
    payload = {"provider": PROVIDER, "model": model, "thinking": THINKING, "schema": output_model.model_json_schema(),
               "system": SYSTEM_RULES, "docs": doc_text, "instruction": instruction}
    parts = ["DOCUMENTS:\n\n" + doc_text, instruction]
    return _cached_call(payload, output_model,
                        lambda: _safe(stats, lambda: _call(model, SYSTEM_RULES, parts, output_model, stats)))


class _Transcript(BaseModel):
    text: str
    legible: bool
    notes: str | None = None


TRANSCRIBE = ("Transcribe all text in this document image exactly as written, line by line, including handwriting, "
              "stamps and signature lines. Write [signature] where a signature mark is present and [blank signature] "
              "where a signature line is empty. Write [illegible] for anything you cannot read. Do not add anything else.")


def _transcribe(data: bytes, mime: str, stats: RunStats) -> str | None:
    payload = {"provider": PROVIDER, "transcribe": hashlib.sha256(data).hexdigest(), "model": EXTRACT_MODEL}
    t = _cached_call(payload, _Transcript, lambda: _safe(
        stats, lambda: _call(EXTRACT_MODEL, None, [(data, mime), TRANSCRIBE], _Transcript, stats)))
    return t.text if t is not None else None


def transcribe_image(doc: Document, stats: RunStats) -> Document:
    """Give scanned pages text: photos/images, and PDF pages with no text layer (real scans).

    Citations into these pages are verified against the transcript; because the
    transcript itself came from a model, agents lower confidence for these sources.
    A page that can't be transcribed stays empty, so nothing on it can be cited.
    """
    if doc.kind == "image" and not doc.pages:
        ext = doc.path.suffix.lower().lstrip(".")
        text = _transcribe(doc.path.read_bytes(), "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}", stats)
        if text is not None:
            doc.pages, doc.transcribed = [text], True
    elif doc.kind == "pdf" and any(len(p.strip()) < 20 for p in doc.pages):
        import io

        import pdfplumber

        with pdfplumber.open(doc.path) as pdf:
            for i, page in enumerate(pdf.pages):
                if len(doc.pages[i].strip()) >= 20:
                    continue
                buf = io.BytesIO()
                page.to_image(resolution=150).original.save(buf, "PNG")
                text = _transcribe(buf.getvalue(), "image/png", stats)
                if text is not None:
                    doc.pages[i], doc.transcribed = text, True
    return doc
