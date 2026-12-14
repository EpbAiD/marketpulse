"""Asks a free AI model, hosted by GitHub, to propose the next design to test.

The model only ever picks settings from a fixed menu. It cannot run code,
change a file or decide anything: its answer is checked against the menu, and
the fixed rules in PROTOCOL.md decide whether a design is ever used.

    python -m scorecard.agent --probe     # is the model service reachable?

Uses only the standard library and the token GitHub gives every workflow, so
there is no key to store and nothing to pay for.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

API = "https://models.github.ai"
# Tried in this order; the first that answers is used. DESIGN_MODELS overrides.
PREFERRED = [
    "openai/gpt-4.1-mini",
    "openai/gpt-4o-mini",
    "openai/gpt-4.1",
    "meta/llama-3.3-70b-instruct",
    "mistral-ai/mistral-medium-2505",
    "microsoft/phi-4",
]
EXCLUDED = ("anthropic", "claude")     # the project owner's choice of providers


def _call(method: str, path: str, token: str, body: dict | None = None, timeout: int = 90):
    request = urllib.request.Request(
        API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "scorecard-design-agent"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read().decode(errors="replace")
        try:
            return json.loads(text)
        except ValueError:
            kind = response.headers.get("Content-Type", "?")
            raise RuntimeError(f"HTTP {response.status}, {kind}, not JSON: {text[:160]!r}") from None


def _why(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        try:
            detail = exc.read().decode(errors="replace")[:200].replace("\n", " ")
        except Exception:
            detail = ""
        return f"HTTP {exc.code} {detail}"
    return f"{type(exc).__name__}: {exc}"[:200]


def allowed(model_id: str) -> bool:
    return not any(word in model_id.lower() for word in EXCLUDED)


def candidates() -> list[str]:
    named = [m.strip() for m in os.environ.get("DESIGN_MODELS", "").split(",") if m.strip()]
    return [m for m in (named or PREFERRED) if allowed(m)]


def catalog(token: str) -> list[str]:
    listing = _call("GET", "/catalog/models", token)
    return [m["id"] for m in listing if isinstance(m, dict) and "id" in m]


def chat(token: str, model: str, system: str, user: str) -> str:
    reply = _call("POST", "/inference/chat/completions", token, {
        "model": model, "temperature": 0.7, "max_tokens": 600,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    return reply["choices"][0]["message"]["content"] or ""


def first_json(text: str) -> dict | None:
    """The first JSON object in a reply, however the model wrapped it."""
    for found in re.finditer(r"\{", text):
        depth = 0
        for end in range(found.start(), len(text)):
            depth += (text[end] == "{") - (text[end] == "}")
            if depth == 0:
                try:
                    value = json.loads(text[found.start():end + 1])
                except ValueError:
                    break
                return value if isinstance(value, dict) else None
    return None


def ask(system: str, user: str) -> tuple[dict | None, str]:
    """(answer, which model gave it). The answer is None if no model gave usable JSON."""
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        print("No GITHUB_TOKEN in the environment; the model cannot be asked.", file=sys.stderr)
        return None, ""
    for model in candidates():
        try:
            answer = first_json(chat(token, model, system, user))
        except Exception as exc:
            print(f"  {model}: {_why(exc)}", file=sys.stderr)
            continue
        if answer is not None:
            return answer, model
        print(f"  {model}: replied without usable JSON", file=sys.stderr)
    return None, ""


def probe() -> int:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        print("No GITHUB_TOKEN in the environment.")
        return 1
    try:
        ids = catalog(token)
        usable = [m for m in ids if allowed(m)]
        print(f"Catalogue: {len(ids)} models, {len(usable)} usable here.")
        print("  " + "\n  ".join(usable))
    except Exception as exc:
        print(f"Catalogue not readable: {_why(exc)}")
    answer, model = ask("You answer with JSON only.", 'Reply with exactly this JSON: {"ready": true}')
    print(f"Answer: {answer} from {model or 'no model'}")
    return 0 if answer else 1


if __name__ == "__main__":
    if "--probe" in sys.argv:
        raise SystemExit(probe())
    print(__doc__)
