"""Ask a text-only model questions about known screens, from each mix of layers, and grade it.

    python3 eval/ask.py --url http://127.0.0.1:8080/v1 --label qwen3.5-4b-cpu [--no-think] [--mixes all,none]

Reads eval/out/*.json (from prepare.py) and eval/questions.json. Standard library only, so it
runs anywhere a model endpoint is reachable (OpenAI-compatible /chat/completions).
Writes eval/results/<label>.raw.jsonl (every answer) and <label>.summary.json, and prints tables.
"""

import argparse
import json
import re
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent

MIXES = {
    "none": [],
    "dom": ["dom"],
    "ocr": ["ocr"],
    "regions": ["regions"],
    "grid": ["grid"],
    "diff": ["diff"],
    "dom+regions+diff": ["dom", "regions", "diff"],
    "ocr+regions+diff": ["ocr", "regions", "diff"],
    "ocr+grid+diff": ["ocr", "grid", "diff"],
    "dom+ocr": ["dom", "ocr"],
    "dom+ocr+regions+diff": ["dom", "ocr", "regions", "diff"],
    "all": ["dom", "ocr", "regions", "grid", "diff"],
    "caption": ["caption"],
    "caption+ocr+regions+diff": ["caption", "ocr", "regions", "diff"],
    "caption+dom+regions+diff": ["caption", "dom", "regions", "diff"],
}
DEFAULT_MIXES = [m for m in MIXES if "caption" not in m]

SYSTEM = (
    "You cannot see the screen. A tool has described it in text below. Answer the question from "
    "that description in one short sentence. If the description does not tell you, say 'unknown'."
)


def prompt_for(rec, layers):
    parts = [rec["header"]] + [rec["layers"][l] for l in layers if l in rec["layers"]]
    if len(parts) == 1:
        parts.append("(No description of the screen is available.)")
    return "\n\n".join(parts)


def grade(answer, q):
    a = re.sub(r"<think>.*?</think>", "", answer, flags=re.S | re.I).strip()
    ok = re.search(q["accept"], a, re.I) is not None
    if ok and q.get("reject") and re.search(q["reject"], a, re.I):
        ok = False
    return ok, a


def call(url, model, system, user, no_think, timeout, max_tokens=160):
    body = {"model": model, "temperature": 0, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if no_think:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    ch = d["choices"][0]
    content = ch["message"].get("content") or ""
    # A reasoning model can spend max_tokens thinking and return no answer: that is a harness
    # failure, not a wrong answer, so it is reported as an error row rather than graded.
    stripped = re.sub(r"<think>.*?(</think>|$)", "", content, flags=re.S | re.I).strip()
    if not stripped or ch.get("finish_reason") == "length":
        raise ValueError(f"empty or cut-off answer (finish_reason={ch.get('finish_reason')}); "
                         f"raise --max-tokens or turn reasoning off")
    return content, d.get("usage", {})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", default="local")
    ap.add_argument("--label", required=True)
    ap.add_argument("--mixes", default=",".join(DEFAULT_MIXES), help="caption mixes need prepared captions")
    ap.add_argument("--fixtures", help="comma list of fixture ids (default all prepared)")
    ap.add_argument("--no-think", action="store_true", help="send chat_template_kwargs enable_thinking=false")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--max-tokens", type=int, default=160)
    ap.add_argument("--fill-errors", action="store_true",
                    help="re-ask only the rows of <label>.raw.jsonl that errored (engine died), in place")
    ap.add_argument("--regrade", action="store_true",
                    help="re-grade <label>.raw.jsonl against the current questions.json; asks nothing")
    a = ap.parse_args(argv)
    if a.regrade:
        return regrade(a.label)
    if a.fill_errors:
        return fill_errors(a)
    spec = json.loads((HERE / "questions.json").read_text())
    mixes = [m.strip() for m in a.mixes.split(",")]
    for m in mixes:
        if m not in MIXES:
            ap.error(f"unknown mix {m}")
    only = set(a.fixtures.split(",")) if a.fixtures else None
    res_dir = HERE / "results"
    res_dir.mkdir(exist_ok=True)
    raw = (res_dir / f"{a.label}.raw.jsonl").open("w")
    rows = []
    for fx in spec["fixtures"]:
        if only and fx["id"] not in only:
            continue
        p = HERE / "out" / f"{fx['id']}.json"
        if not p.exists():
            print(f"skip {fx['id']}: not prepared", file=sys.stderr)
            continue
        rec = json.loads(p.read_text())
        # fixture -> mix -> question keeps the screen text as a shared prefix, so a server with
        # prompt caching only processes the question for the 2nd and later questions.
        for mix in mixes:
            screen = prompt_for(rec, MIXES[mix])
            for qi, q in enumerate(fx["questions"]):
                user = f"{screen}\n\nQuestion: {q['q']}"
                t = time.perf_counter()
                try:
                    ans, usage = call(a.url, a.model, SYSTEM, user, a.no_think, a.timeout, a.max_tokens)
                    err = None
                except Exception as e:
                    ans, usage, err = "", {}, f"{type(e).__name__}: {e}"
                ok, clean = grade(ans, q)
                row = {"fixture": fx["id"], "mode": fx["mode"], "mix": mix, "q": qi, "kind": q["kind"],
                       "ok": ok, "answer": clean[:300], "error": err, "prompt_tokens": usage.get("prompt_tokens"),
                       "screen_chars": len(screen), "seconds": round(time.perf_counter() - t, 2)}
                rows.append(row)
                raw.write(json.dumps(row) + "\n")
                raw.flush()
                print(f"{fx['id']:14s} {mix:17s} q{qi} {'PASS' if ok else 'fail'}  {clean[:70]!r}", flush=True)
    raw.close()
    summary = summarise(rows)
    summary["label"] = a.label
    (res_dir / f"{a.label}.summary.json").write_text(json.dumps(summary, indent=1))
    print_tables(summary, mixes)
    errors = sum(1 for r in rows if r["error"])
    if errors:
        print(f"\n{errors} call(s) failed: see the raw file", file=sys.stderr)
        return 1
    return 0


def fill_errors(a):
    """Re-ask the error rows of an earlier run, keeping every answered row as it was."""
    spec = json.loads((HERE / "questions.json").read_text())
    qs = {fx["id"]: fx["questions"] for fx in spec["fixtures"]}
    p = HERE / "results" / f"{a.label}.raw.jsonl"
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    todo = [r for r in rows if r.get("error")]
    print(f"{len(todo)} error row(s) to re-ask")
    for r in todo:
        rec = json.loads((HERE / "out" / f"{r['fixture']}.json").read_text())
        q = qs[r["fixture"]][r["q"]]
        user = f"{prompt_for(rec, MIXES[r['mix']])}\n\nQuestion: {q['q']}"
        t = time.perf_counter()
        try:
            ans, usage = call(a.url, a.model, SYSTEM, user, a.no_think, a.timeout, a.max_tokens)
            err = None
        except Exception as e:
            ans, usage, err = "", {}, f"{type(e).__name__}: {e}"
        ok, clean = grade(ans, q)
        r.update(ok=ok, answer=clean[:300], error=err, prompt_tokens=usage.get("prompt_tokens"),
                 seconds=round(time.perf_counter() - t, 2), refilled=True)
        print(f"{r['fixture']:14s} {r['mix']:17s} q{r['q']} {'PASS' if ok else 'fail'}  {err or clean[:70]!r}", flush=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    s = summarise(rows)
    s["label"] = a.label
    (HERE / "results" / f"{a.label}.summary.json").write_text(json.dumps(s, indent=1))
    print_tables(s, list(MIXES))
    return 1 if s["errors"] else 0


def regrade(label):
    spec = json.loads((HERE / "questions.json").read_text())
    qs = {fx["id"]: fx["questions"] for fx in spec["fixtures"]}
    p = HERE / "results" / f"{label}.raw.jsonl"
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    changed = 0
    for r in rows:
        ok, _ = grade(r["answer"], qs[r["fixture"]][r["q"]])
        changed += ok != r["ok"]
        r["ok"] = ok
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    s = summarise(rows)
    s["label"] = label
    (HERE / "results" / f"{label}.summary.json").write_text(json.dumps(s, indent=1))
    print(f"re-graded {len(rows)} answers, {changed} changed")
    print_tables(s, list(MIXES))
    return 0


def summarise(rows):
    by = lambda key: defaultdict(lambda: [0, 0])  # noqa: E731
    overall, stratum, kind, tokens = by(0), by(0), by(0), defaultdict(list)
    for r in rows:
        for table, k in ((overall, r["mix"]), (stratum, (r["mix"], r["mode"])), (kind, (r["mix"], r["kind"]))):
            table[k][0] += r["ok"]
            table[k][1] += 1
        if r["prompt_tokens"]:
            tokens[r["mix"]].append(r["prompt_tokens"])
    return {
        "overall": {m: v for m, v in overall.items()},
        "by_mode": {f"{m}|{s}": v for (m, s), v in stratum.items()},
        "by_kind": {f"{m}|{k}": v for (m, k), v in kind.items()},
        "mean_prompt_tokens": {m: round(sum(v) / len(v)) for m, v in tokens.items()},
        "n_rows": len(rows),
        "errors": sum(1 for r in rows if r.get("error")),
    }


def print_tables(s, mixes):
    modes = sorted({k.split("|")[1] for k in s["by_mode"]})
    kinds = sorted({k.split("|")[1] for k in s["by_kind"]})
    head = ["mix", "all", *modes, *kinds, "tokens"]
    print("\n| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for m in mixes:
        if m not in s["overall"]:
            continue
        cell = lambda v: f"{v[0]}/{v[1]}" if v else "-"  # noqa: E731
        row = [m, cell(s["overall"][m])]
        row += [cell(s["by_mode"].get(f"{m}|{x}")) for x in modes]
        row += [cell(s["by_kind"].get(f"{m}|{x}")) for x in kinds]
        row.append(str(s["mean_prompt_tokens"].get(m, "-")))
        print("| " + " | ".join(row) + " |")


if __name__ == "__main__":
    sys.exit(main())
