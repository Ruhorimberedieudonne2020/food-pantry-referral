"""Calls the private vLLM server through its OpenAI-compatible endpoint and
checks the draft against the rows it was given.

Design (revised after testing on the deployed CPU server): the app writes
the parts it already knows (the "N pantries near X are open on Y" line,
the numbering, and the "last checked" line), and the model rewrites one
pantry at a time into a plain-language paragraph. The per-pantry requests
are sent to vLLM concurrently, so vLLM batches them. With one prompt for
the whole sheet, the 0.5B model wrote tables, invented extra entries, or
dropped a pantry; per-pantry prompts with two worked examples did not.

The browser never talks to vLLM and never sees the API key: only this
module, running on the app host, sends requests to VLLM_BASE_URL (a
private VPC address)."""

import logging
import re
import time as _time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

from openai import OpenAI

from .config import settings
from .directory import fmt_time
from .models import Pantry

log = logging.getLogger("pantry.llm")

SYSTEM_PROMPT = (
    "You rewrite one food pantry's directory entry as one short paragraph for a person "
    "who needs groceries. Use only the facts given. Always include the day and hours, "
    "the address, and the phone number written as 'Call <phone>.' "
    "Do not add facts, greetings, or closing remarks. Do not use markdown."
)

# Two worked examples (made-up pantries) steer the small model to the format.
_EXAMPLES = [
    (
        "Elm Park Pantry | Friday 2:00 p.m. to 4:00 p.m. | 7 Elm Road | Call 202-555-0001. | "
        "Bring a photo ID | Use the main door",
        "Elm Park Pantry: Friday, 2:00 p.m. to 4:00 p.m., at 7 Elm Road. Call 202-555-0001. "
        "Bring a photo ID. Use the main door.",
    ),
    (
        "Oak Hill Food Closet | Sunday 9:00 a.m. to 11:00 a.m. | 52 Oak Hill Drive (church hall) | "
        "Call 202-555-0002. | No ID needed; bring a bag | Knock at the green door",
        "Oak Hill Food Closet: Sunday, 9:00 a.m. to 11:00 a.m., at 52 Oak Hill Drive (church hall). "
        "Call 202-555-0002. No ID is needed; bring a bag. Knock at the green door.",
    ),
]


@dataclass
class Generation:
    content: str
    model: str
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None


class SheetGenerator(Protocol):
    def __call__(self, rows: list[Pantry], neighborhood: str, day_name: str) -> Generation: ...


def row_facts(r: Pantry) -> str:
    return (
        f"{r.name} | {r.day_name} {fmt_time(r.opens_at)} to {fmt_time(r.closes_at)} | "
        f"{r.address} | Call {r.phone}. | {r.what_to_bring} | {r.pickup_note}"
    )


def build_row_messages(r: Pantry) -> list[dict]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for user, assistant in _EXAMPLES:
        messages += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
    messages.append({"role": "user", "content": row_facts(r)})
    return messages


def assemble_sheet(rows: list[Pantry], paragraphs: list[str], neighborhood: str, day_name: str) -> str:
    """The app, not the model, writes the count line, numbering, and date line."""
    n = len(rows)
    head = f"{'1 pantry' if n == 1 else f'{n} pantries'} near {neighborhood} {'is' if n == 1 else 'are'} open on {day_name}."
    if n == 1:
        body = paragraphs[0]
    else:
        body = "\n\n".join(f"{i}. {p}" for i, p in enumerate(paragraphs, start=1))
    verified = max(r.last_verified for r in rows).strftime("%B %-d, %Y")
    foot = f"These hours were last checked on {verified}. If you can, call before you go."
    return f"{head}\n\n{body}\n\n{foot}"


_MARKDOWN_RE = re.compile(r"\*\*|__|^#+\s*", re.MULTILINE)


def clean_output(text: str) -> str:
    """Drop markdown emphasis/headings and extra blank lines; the sheet is
    shown and printed as plain text."""
    text = _MARKDOWN_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            base_url=settings.vllm_base_url,
            api_key=settings.vllm_api_key,
            timeout=settings.vllm_timeout_seconds,
            max_retries=0,
        )
    return _client


def _call_model(r: Pantry):
    return _get_client().chat.completions.create(
        model=settings.vllm_model,
        messages=build_row_messages(r),
        temperature=0.1,
        max_tokens=120,  # one paragraph; stops runaway output
    )


def missing_facts(r: Pantry, paragraph: str) -> list[str]:
    """The facts a person needs to reach the pantry that the paragraph left out."""
    text = paragraph.lower()
    street = r.address.split("(")[0].strip()
    facts = (("name", r.name), ("address", street), ("phone", r.phone), ("opening time", fmt_time(r.opens_at)))
    return [label for label, value in facts if value.lower() not in text]


def _generate_paragraph(r: Pantry):
    """Ask once; if the paragraph dropped the name, address, phone, or opening
    time, ask once more for this pantry and keep the more complete answer.
    Returns (paragraph, responses)."""
    responses = [_call_model(r)]
    best = clean_output(responses[0].choices[0].message.content or "")
    gaps = missing_facts(r, best)
    if gaps:
        responses.append(_call_model(r))
        retry = clean_output(responses[1].choices[0].message.content or "")
        retry_gaps = missing_facts(r, retry)
        log.info("vllm_retry pantry=%r missing=%s retry_missing=%s", r.name, gaps, retry_gaps)
        if len(retry_gaps) < len(gaps):
            best = retry
    return best, responses


def generate_sheet(rows: list[Pantry], neighborhood: str, day_name: str) -> Generation:
    """One chat completion per kept pantry, sent concurrently (plus one retry
    for a pantry whose paragraph dropped a key fact). latency_ms is
    the wall-clock time from sending the first request to vLLM until the
    last full response arrives."""
    start = _time.perf_counter()
    with ThreadPoolExecutor(max_workers=len(rows)) as pool:
        results = list(pool.map(_generate_paragraph, rows))
    latency_ms = round((_time.perf_counter() - start) * 1000)

    paragraphs = [paragraph for paragraph, _ in results]
    responses = [resp for _, resps in results for resp in resps]
    usages = [r.usage for r in responses if r.usage]
    gen = Generation(
        content=assemble_sheet(rows, paragraphs, neighborhood, day_name),
        model=responses[0].model or settings.vllm_model,
        latency_ms=latency_ms,
        prompt_tokens=sum(u.prompt_tokens for u in usages) if usages else None,
        completion_tokens=sum(u.completion_tokens for u in usages) if usages else None,
    )
    # This log line is the trace used for the README measurement.
    log.info(
        "vllm_request model=%s rows=%d calls=%d latency_ms=%d prompt_tokens=%s completion_tokens=%s",
        gen.model, len(rows), len(responses), gen.latency_ms, gen.prompt_tokens, gen.completion_tokens,
    )
    return gen


PHONE_RE = re.compile(r"\b(?:\d{3}-)?\d{3}-\d{4}\b")  # 202-555-0142 or 555-0142
ENTRY_RE = re.compile(r"^\s*\d+\.\s", re.MULTILINE)


def check_sheet(content: str, rows: list[Pantry]) -> list[dict]:
    """Compare the draft with the kept rows so the volunteer can see at a
    glance whether the model dropped or invented a fact."""
    checks: list[dict] = []
    text = content.lower()
    for r in rows:
        street = r.address.split("(")[0].strip()
        for label, value in (
            ("name", r.name),
            ("address", street),
            ("phone", r.phone),
            ("opening time", fmt_time(r.opens_at)),
        ):
            found = value.lower() in text
            checks.append(
                {"ok": found, "text": f"{r.name}: {label} {value} {'appears' if found else 'is missing'}"}
            )
    entries = len(ENTRY_RE.findall(content))
    expected = len(rows)
    if entries > expected or (expected > 1 and entries != expected):
        checks.append(
            {"ok": False, "text": f"The sheet lists {entries} numbered entries but {expected} pantr{'y was' if expected == 1 else 'ies were'} kept"}
        )
    else:
        checks.append({"ok": True, "text": f"Entry count matches the {expected} kept pantr{'y' if expected == 1 else 'ies'}"})
    # Numbers the directory itself gives (the pantry's phone, or one named in its notes) are allowed.
    allowed = {r.phone for r in rows} | {n for r in rows for n in PHONE_RE.findall(f"{r.what_to_bring} {r.pickup_note}")}
    for phone in sorted(set(PHONE_RE.findall(content)) - allowed):
        checks.append({"ok": False, "text": f"Phone {phone} is not in the kept rows"})
    return checks
