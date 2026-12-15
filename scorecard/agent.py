"""Asks a small open AI model to propose the next design to test.

The model runs on the workflow's own machine (see start_model.sh), so there is
no outside AI service, no key to store and nothing to pay for. It only ever
picks settings from a fixed menu. It cannot run code, change a file or decide
anything: its answer is checked against the menu, and the fixed rules in
PROTOCOL.md decide whether a design is ever used.

    python -m scorecard.agent --probe                 # is a model running and answering?
    python -m scorecard.agent --propose BRIEF OUT [TRIED]   # ask the question in BRIEF, save the answer

Standard library only, so it runs before anything is installed.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request

URL = os.environ.get("DESIGN_MODEL_URL", "http://127.0.0.1:11434")
SYSTEM = ("You help choose settings for a statistical forecasting model. "
          "You reply with one JSON object and nothing else.")


def chat(model: str, system: str, user: str, timeout: int = 900) -> str:
    body = {"model": model, "stream": False, "format": "json",
            "options": {"temperature": 0.7, "num_ctx": 4096, "num_predict": 400},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    request = urllib.request.Request(URL + "/api/chat", method="POST", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())["message"]["content"] or ""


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
    """(answer, which model gave it). The answer is None when no usable JSON came back."""
    model = os.environ.get("DESIGN_MODEL", "")
    if not model:
        print("No model is running (DESIGN_MODEL is not set).", file=sys.stderr)
        return None, ""
    try:
        answer = first_json(chat(model, system, user))
    except Exception as exc:
        print(f"{model}: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        return None, model
    if answer is None:
        print(f"{model}: replied without usable JSON", file=sys.stderr)
    return answer, model


def probe() -> int:
    started = time.time()
    answer, model = ask("You answer with JSON only.",
                        'Three settings are offered: "a", "b", "c". Reply with JSON like {"choice": "b", "reason": "..."}.')
    print(f"Model: {model or 'none'}. Answer: {answer}. Took {time.time() - started:.0f} seconds.")
    return 0 if answer else 1


MENU_KEYS = ("windows", "vix", "vix_change", "market", "ridge", "train_days")


def settings(answer: dict) -> str:
    """The menu settings in an answer, in one spelling, for spotting a repeat."""
    picked = {k: answer.get(k) for k in MENU_KEYS}
    if isinstance(picked["windows"], list):
        try:
            picked["windows"] = sorted(picked["windows"])
        except TypeError:
            pass
    if isinstance(picked["ridge"], (int, float)) and not isinstance(picked["ridge"], bool):
        picked["ridge"] = float(picked["ridge"])
    return json.dumps(picked, sort_keys=True)


def propose(brief_path: str, out_path: str, tried_path: str | None = None, want: int = 3, attempts: int = 6) -> int:
    """Ask the model the question in `brief_path` until it has given `want` different designs.

    A small model often hands back a design it was just shown, so an answer
    that repeats one is sent back with a note. Never fails: with no usable
    answer the next job takes a design from the fixed list instead.
    """
    with open(brief_path) as f:
        brief = f.read()
    tried = set()
    if tried_path and os.path.exists(tried_path):
        with open(tried_path) as f:
            tried = {settings(spec) for spec in json.load(f)}
    answers, model, note = [], "", ""
    for attempt in range(1, attempts + 1):
        answer, model = ask(SYSTEM, brief + note)
        print(f"Attempt {attempt}. Model: {model or 'none'}. Answer: {answer}", flush=True)
        if not model:
            break
        if answer is None:
            continue
        if settings(answer) in tried:
            note = ("\nYour last answer repeated a design that is in use or already proposed:\n" + settings(answer)
                    + "\nChange at least one setting and answer again.\n")
            continue
        answers.append(answer)
        tried.add(settings(answer))
        if len(answers) >= want:
            break
        note = ("\nAlready proposed in this session, so do not repeat them:\n"
                + "\n".join(settings(a) for a in answers) + "\nPropose a different one.\n")
    with open(out_path, "w") as f:
        json.dump({"answers": answers, "model": model}, f)
    return 0


if __name__ == "__main__":
    if "--probe" in sys.argv:
        raise SystemExit(probe())
    if len(sys.argv) in (4, 5) and sys.argv[1] == "--propose":
        raise SystemExit(propose(*sys.argv[2:]))
    print(__doc__)
