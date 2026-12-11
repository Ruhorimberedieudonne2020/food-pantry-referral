"""Calls the private vLLM server through its OpenAI-compatible endpoint and
checks the draft against the rows it was given.

The browser never talks to vLLM and never sees the API key: only this
module, running on the app host, sends requests to VLLM_BASE_URL (a
private VPC address)."""

import logging
import re
import time as _time
from dataclasses import dataclass
from typing import Protocol

from openai import OpenAI

from .config import settings
from .directory import fmt_time
from .models import Pantry

log = logging.getLogger("pantry.llm")

SYSTEM_PROMPT = (
    "You write short referral sheets for people who need to pick up groceries. "
    "Use only the facts you are given. Never add a pantry, phone number, address, "
    "or opening time that is not in the list. Write in plain, friendly language "
    "that a stranger can follow. Do not use markdown symbols."
)


@dataclass
class Generation:
    content: str
    model: str
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None


class SheetGenerator(Protocol):
    def __call__(self, rows: list[Pantry], neighborhood: str, day_name: str) -> Generation: ...


def build_messages(rows: list[Pantry], neighborhood: str, day_name: str) -> list[dict]:
    """A fill-in-the-blanks layout works far better than prose instructions
    with a 0.5B model: tested on the deployed server, prose instructions
    produced a markdown table, while this layout produced the sheet."""
    facts = "\n".join(
        f"- {r.name} | {r.day_name} {fmt_time(r.opens_at)} to {fmt_time(r.closes_at)} | "
        f"{r.address} | {r.phone} | {r.what_to_bring} | {r.pickup_note}"
        for r in rows
    )
    template = "\n".join(
        f"{i}. <name> - <day>, <opening time> to <closing time>, at <address>. "
        "Call <phone>. <what to bring>. <how to get in>."
        for i in range(1, len(rows) + 1)
    )
    verified = max(r.last_verified for r in rows).strftime("%B %-d, %Y")
    count = "1 pantry" if len(rows) == 1 else f"{len(rows)} pantries"
    verb = "is" if len(rows) == 1 else "are"
    user = (
        "Facts (name | hours | address | phone | what to bring | how to get in):\n"
        f"{facts}\n\n"
        "Rewrite these facts as a referral sheet in plain sentences. Do not use a table. "
        "Copy this exact layout and fill in each <...> from the facts, keeping the same order:\n\n"
        f"{count} near {neighborhood} {verb} open on {day_name}.\n"
        f"{template}\n"
        f"These hours were last checked on {verified}. If you can, call before you go."
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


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


def generate_sheet(rows: list[Pantry], neighborhood: str, day_name: str) -> Generation:
    """One non-streaming chat completion. latency_ms is the wall-clock time
    from sending the request to vLLM until the full response arrives."""
    messages = build_messages(rows, neighborhood, day_name)
    start = _time.perf_counter()
    resp = _get_client().chat.completions.create(
        model=settings.vllm_model,
        messages=messages,
        temperature=0.1,
        max_tokens=400,
    )
    latency_ms = round((_time.perf_counter() - start) * 1000)
    usage = resp.usage
    gen = Generation(
        content=clean_output(resp.choices[0].message.content or ""),
        model=resp.model or settings.vllm_model,
        latency_ms=latency_ms,
        prompt_tokens=usage.prompt_tokens if usage else None,
        completion_tokens=usage.completion_tokens if usage else None,
    )
    # This log line is the trace used for the README measurement.
    log.info(
        "vllm_request model=%s rows=%d latency_ms=%d prompt_tokens=%s completion_tokens=%s",
        gen.model, len(rows), gen.latency_ms, gen.prompt_tokens, gen.completion_tokens,
    )
    return gen


PHONE_RE = re.compile(r"\b\d{3}-\d{4}\b")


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
    allowed = {r.phone for r in rows}
    for phone in sorted(set(PHONE_RE.findall(content)) - allowed):
        checks.append({"ok": False, "text": f"Phone {phone} is not in the kept rows"})
    return checks
