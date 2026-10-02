#!/usr/bin/env python3
"""Shared plumbing for the OPTIONAL AI-assisted scripts (transcribe_api,
llm_annotate, vlm_labels). Stdlib only -- HTTPS via urllib, no SDK.

The core tool never imports this: AI assistance is an adjunct that activates
only when OPENAI_API_KEY is set. It works with any OpenAI-compatible
endpoint; set OPENAI_BASE_URL (default https://api.openai.com/v1) to use
another provider or a LOCAL server (Ollama, LM Studio, llama.cpp), in which
case no participant data leaves the machine.

PRIVACY: with a cloud endpoint, whatever a script sends (audio, transcript
text, video frames) is transmitted to that provider. Each script prints
exactly what it is about to send and to where before doing so. Check your
IRB/consent terms before pointing these at cloud APIs.

The pure helpers at the bottom (parse_segments, extract_json,
validate_spans) are tested by tests/test_ai.py without any network.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

DEFAULT_BASE = "https://api.openai.com/v1"


def base_url():
    return (os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE).rstrip("/")


def api_key():
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit(
            "OPENAI_API_KEY is not set. These AI scripts are optional -- the "
            "coder itself never needs a key.\n"
            "  export OPENAI_API_KEY=sk-...          # enable\n"
            "  export OPENAI_BASE_URL=http://localhost:11434/v1   # or use a\n"
            "  local OpenAI-compatible server so no data leaves this machine")
    return key


def privacy_banner(what):
    """Called once per run, BEFORE anything is transmitted."""
    url = base_url()
    local = "localhost" in url or "127.0.0.1" in url
    print(f"sending {what} to {url}"
          + ("  (local endpoint: data stays on this machine)" if local else
             "  (CLOUD endpoint: this data leaves your machine -- check your "
             "IRB/consent terms)"), file=sys.stderr)


def _request(req, tries=3):
    last = None
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:400]
            if e.code in (429, 500, 502, 503) and attempt + 1 < tries:
                wait = 2 ** (attempt + 1)
                print(f"  HTTP {e.code}, retrying in {wait}s…", file=sys.stderr)
                time.sleep(wait)
                last = f"HTTP {e.code}: {body}"
                continue
            raise SystemExit(f"API error HTTP {e.code}: {body}")
        except urllib.error.URLError as e:
            raise SystemExit(f"cannot reach {base_url()}: {e.reason}")
    raise SystemExit(f"API kept failing: {last}")


def post_json(path, payload):
    req = urllib.request.Request(
        base_url() + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + api_key()})
    return _request(req)


def post_multipart(path, fields, file_name, file_bytes, file_ctype):
    body, boundary = encode_multipart(fields, "file", file_name,
                                      file_bytes, file_ctype)
    req = urllib.request.Request(
        base_url() + path, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                 "Authorization": "Bearer " + api_key()})
    return _request(req)


def chat(messages, model, json_mode=True):
    """One chat-completions call -> the assistant's text content."""
    payload = {"model": model, "messages": messages}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    try:
        r = post_json("/chat/completions", payload)
    except SystemExit as e:
        # some compatible servers reject response_format; retry plain
        if json_mode and "response_format" in str(e):
            r = post_json("/chat/completions",
                          {"model": model, "messages": messages})
        else:
            raise
    return r["choices"][0]["message"]["content"]


# ---------------------------------------------------------------- pure helpers
def encode_multipart(fields, file_field, file_name, file_bytes, file_ctype):
    """(body_bytes, boundary) for a multipart/form-data upload."""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out += [f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                f"{v}\r\n".encode()]
    out += [f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; '
            f'filename="{file_name}"\r\n'
            f"Content-Type: {file_ctype}\r\n\r\n".encode(),
            file_bytes, b"\r\n", f"--{boundary}--\r\n".encode()]
    return b"".join(out), boundary


def parse_segments(resp):
    """A transcription verbose_json response -> [{t0, t1, text}], skipping
    empty and non-increasing segments."""
    out = []
    for seg in resp.get("segments") or []:
        text = (seg.get("text") or "").strip()
        t0, t1 = seg.get("start"), seg.get("end")
        if not text or t0 is None or t1 is None or float(t1) <= float(t0):
            continue
        out.append({"t0": round(float(t0), 2), "t1": round(float(t1), 2),
                    "text": text})
    return out


def extract_json(text):
    """The first balanced JSON object in a model reply (handles ``` fences
    and prose around it), or None."""
    at = text.find("{")
    while at >= 0:
        depth = 0
        in_str = esc = False
        for i in range(at, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[at:i + 1])
                    except ValueError:
                        break
        at = text.find("{", at + 1)
    return None


def validate_spans(spans, codebook, t0, t1):
    """Model-proposed spans -> (kept, dropped). Keeps only spans naming a
    real time-scope (group, label), with numeric bounds clamped to [t0, t1]
    and positive length; a `sub` must be a real child of that label and a
    `sub2` a real child of that sub. Every kept span is marked machine-made."""
    known = {}
    for g in codebook.get("groups") or []:
        if (g.get("scope") or "time") != "time":
            continue
        for l in g.get("labels") or []:
            known[(g.get("name"), l.get("name"))] = \
                {c.get("name"): {gc.get("name") for gc in c.get("children") or []}
                 for c in l.get("children") or []}
    kept, dropped = [], []
    for sp in spans or []:
        if not isinstance(sp, dict):
            dropped.append(("not an object", sp))
            continue
        key = (sp.get("group"), sp.get("label"))
        if key not in known:
            dropped.append(("unknown group/label", sp))
            continue
        try:
            a, b = float(sp["t0"]), float(sp["t1"])
        except (KeyError, TypeError, ValueError):
            dropped.append(("bad bounds", sp))
            continue
        a, b = max(a, float(t0)), min(b, float(t1))
        if b <= a:
            dropped.append(("outside the episode", sp))
            continue
        out = {"group": key[0], "label": key[1],
               "t0": round(a, 3), "t1": round(b, 3)}
        if sp.get("sub"):
            if sp["sub"] in known[key]:
                out["sub"] = sp["sub"]
            else:
                dropped.append(("unknown sub (span kept without it)", sp))
        if sp.get("sub2") and "sub" in out:
            if sp["sub2"] in known[key][out["sub"]]:
                out["sub2"] = sp["sub2"]
            else:
                dropped.append(("unknown sub2 (span kept without it)", sp))
        if sp.get("why"):
            out["why"] = str(sp["why"])[:300]
        kept.append(out)
    return kept, dropped
