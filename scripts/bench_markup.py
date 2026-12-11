"""Benchmark Library markup on the real setup model: seconds per section, tokens/s, invalid JSON, memory.

Uses the sections of the public golden set (tests/golden/library/cases.toml) as test data and the
markup code path itself (most.library.markup.markup_section): prompt, validation, one retry.

    MOST_PROFILE=mac-m2-library uv run python scripts/bench_markup.py --limit 5
    ... --temperature 0.6   # override the 0.1 that markup_section sends, to compare sampling
    ... --db TEST.db --section 1 --section 2 --out sheet.json
                            # sections of a test library, context as in most.library.markup_preview
                            # (Anar's acceptance sheet: time, retries, JSON per section)
    ... --thinking off      # no reasoning: compare speed and quality with the role's default
    ... --rescore a.json b.json
                            # quality of saved runs, no server needed
    ... --concurrency 4     # four sections at once (server started with --parallel 4): wall time
                            # and throughput instead of one section after another
    ... --reasoning-effort low
                            # gpt-oss: its reasoning level (chat template kwarg), instead of --thinking
    ... --db LIB.db --section 6 --book-gold
                            # real textbook sections scored against the book's own Key Terms list
                            # (most.library.book_terms): which of the author's terms the model found

Quality: sections whose title is in tests/golden/library/markup_cases.toml are scored against the
key terms and prerequisites a person wrote (most.eval.markup_quality), before and after clean_terms.

The setup server must be running (scripts/run-qwen-setup-mac.sh); the embedding server must not be
on a 16 GB machine.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sqlite3
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import pymupdf

import tomllib

from most.config import load_config
from most.eval.markup_quality import key_term_found, score_section
from most.eval.retrieval import load_retrieval_set
from most.library.book_terms import book_terms, split_term
from most.library.ingest import is_service
from most.library.markup import (MarkupError, SectionContext, build_section_messages, clean_terms,
                                 markup_section)
from most.library.markup_preview import build_section_context
from most.models.client import ModelClient, ModelError

GOLDEN = Path(__file__).resolve().parents[1] / "tests" / "golden" / "library" / "cases.toml"
MARKUP_GOLDEN = GOLDEN.with_name("markup_cases.toml")


def golden_sections() -> dict[str, dict]:
    with MARKUP_GOLDEN.open("rb") as f:
        return {s["title"]: s for s in tomllib.load(f)["textbook"]["sections"]}


def quality(row: dict, golden: dict[str, dict]) -> dict | None:
    """Score one bench row; rows saved before clean_terms existed hold the raw terms only."""
    markup, gold = row.get("markup"), golden.get(row.get("title", ""))
    if not markup or not gold:
        return None
    if "dropped_terms" not in markup:
        kept, dropped = clean_terms(markup.get("terms") or [])
        markup = {**markup, "terms": list(kept), "dropped_terms": list(dropped)}
    return score_section(markup, gold)


def quality_line(scores: list[dict]) -> str:
    if not scores:
        return "quality: no golden sections"
    total = sum(s["key_total"] for s in scores)
    raw_terms = sum(s["raw_terms"] for s in scores)
    return (f"quality: key terms {sum(s['key_found'] for s in scores)}/{total} after filter "
            f"({sum(s['key_found_raw'] for s in scores)}/{total} raw)   "
            f"dropped {sum(s['dropped'] for s in scores)}/{raw_terms} terms   "
            f"prerequisites {sum(s['prereq_ok'] for s in scores)}/{len(scores)} exact")


def rescore(paths: list[Path]) -> int:
    golden = golden_sections()
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data["rows"] if isinstance(data, dict) else data  # older runs saved the rows alone
        secs = [r["seconds"] for r in rows]
        print(f"{path.name}: ok {sum(r['ok'] for r in rows)}/{len(rows)}   "
              f"seconds/section p50 {statistics.median(secs):.1f}   "
              f"{quality_line([q for r in rows if (q := quality(r, golden))])}")
    return 0


class MeasuredClient(ModelClient):
    """ModelClient that records each chat call's wall time and the server's token timings."""

    def __init__(self, profile, temperature: float | None = None, thinking: bool | None = None,
                 reasoning_effort: str | None = None):
        super().__init__(profile)
        self.temperature = temperature
        self.thinking = thinking
        self.reasoning_effort = reasoning_effort
        self.calls: list[dict] = []

    def chat(self, role, messages, **kw):
        if self.temperature is not None:
            kw["temperature"] = self.temperature
        return super().chat(role, messages, **kw)

    def _post(self, role, path, body):
        if path == "/chat/completions":
            kwargs = dict(body.get("chat_template_kwargs") or {})
            if self.thinking is not None:
                kwargs["enable_thinking"] = self.thinking
            if self.reasoning_effort is not None:
                kwargs["reasoning_effort"] = self.reasoning_effort
            if kwargs:
                body = {**body, "chat_template_kwargs": kwargs}
        t0 = time.perf_counter()
        try:
            resp = super()._post(role, path, body)
        except ModelError as e:
            self.calls.append({"seconds": time.perf_counter() - t0, "error": str(e)})
            raise
        timings = resp.get("timings") or {}
        choice = (resp.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        self.calls.append({
            "seconds": time.perf_counter() - t0,
            "finish_reason": choice.get("finish_reason"),
            "prompt_tokens": (resp.get("usage") or {}).get("prompt_tokens"),
            "completion_tokens": (resp.get("usage") or {}).get("completion_tokens"),
            "gen_tok_s": timings.get("predicted_per_second"),
            "prompt_tok_s": timings.get("prompt_per_second"),
            "reasoning_chars": len(message.get("reasoning_content") or ""),
        })
        return resp


def server_footprint_mb(port: int) -> float | None:
    """Physical footprint of the llama-server on `port` (macOS `top`, includes Metal buffers)."""
    try:
        pid = subprocess.run(["lsof", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True,
                             text=True, check=True).stdout.split()[0]
        out = subprocess.run(["top", "-l", "1", "-pid", pid, "-stats", "mem"], capture_output=True,
                             text=True, check=True).stdout.strip().splitlines()[-1].strip()
    except (subprocess.CalledProcessError, IndexError, FileNotFoundError):
        return None
    units = {"K": 1 / 1024, "M": 1, "G": 1024}
    value = out.rstrip("+-")
    return float(value[:-1]) * units[value[-1]] if value and value[-1] in units else None


def contexts(args, budget: int) -> list[tuple[str, SectionContext]]:
    if args.db:
        with sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True) as db:
            ids = args.section or [r[0] for r in db.execute("select id from section order by id")]
            return [(f"section {sid}", build_section_context(db, sid, budget)) for sid in ids[: args.limit]]
    documents, _ = load_retrieval_set(GOLDEN)
    out = []
    for doc in documents[: args.limit]:
        titles = tuple(d.title for d in documents if d.subject == doc.subject)
        out.append((doc.id, SectionContext(doc.title, doc.text, titles, titles)))
    return out


def book_gold(db_path: Path, section_ids: list[int]) -> dict[int, dict]:
    """Per section: the entries of the book's Key Terms list that belong to it, and all its book terms."""
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        out = {}
        for mid in {r[0] for r in db.execute(
                f"select material_id from section where id in ({','.join('?' * len(section_ids))})", section_ids)}:
            path = db.execute("select path from material where id=?", (mid,)).fetchone()[0]
            secs = [(sid, t, a, b, is_service(k, t)) for sid, t, a, b, k in db.execute(
                "select id,title,page_from,page_to,kind from section where material_id=? order by ord,id", (mid,))]
            with pymupdf.open(path) as doc:
                found = book_terms(doc, secs)
            for sid in section_ids:
                if sid in found.by_section:
                    out[sid] = {"key_terms": found.glossary.get(sid, []), "book_terms": found.by_section[sid]}
        return out


def visible(entries: list[str], text: str) -> list[str]:
    """Key Terms entries whose words occur in the text the model was given (it sees the section's start)."""
    low = text.casefold()
    return [e for e in entries if any(part.casefold() in low for part in split_term(e))]


def book_quality(markup: dict | None, gold: dict | None, text: str = "") -> dict | None:
    if not markup or not gold:
        return None
    kept = list(markup.get("terms") or [])
    book = {t.casefold() for t in gold["book_terms"]}
    seen = visible(gold["key_terms"], text)
    return {"key_total": len(gold["key_terms"]),
            "key_found": sum(key_term_found(k, kept) for k in gold["key_terms"]),
            "visible_total": len(seen),
            "visible_found": sum(key_term_found(k, kept) for k in seen),
            "model_terms": len(kept),
            "model_in_book": sum(t.casefold() in book or key_term_found(t, gold["book_terms"]) for t in kept)}


def book_line(scores: list[dict]) -> str:
    if not scores:
        return ""
    return (f"book: Key Terms found {sum(s['key_found'] for s in scores)}/{sum(s['key_total'] for s in scores)}   "
            f"of those in the text the model saw {sum(s['visible_found'] for s in scores)}/"
            f"{sum(s['visible_total'] for s in scores)}   "
            f"model terms the book also has {sum(s['model_in_book'] for s in scores)}/"
            f"{sum(s['model_terms'] for s in scores)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=5, help="at most this many sections (default 5)")
    ap.add_argument("--temperature", type=float, help="override markup_section's temperature")
    ap.add_argument("--out", type=Path, help="write per-section results as JSON")
    ap.add_argument("--db", type=Path, help="test Library database: mark up its sections instead of the golden set")
    ap.add_argument("--section", type=int, action="append", default=[], help="section id in --db (repeatable)")
    ap.add_argument("--thinking", choices=("on", "off"), help="override the setup role's thinking")
    ap.add_argument("--rescore", type=Path, nargs="+", help="score saved --out files instead of running")
    ap.add_argument("--concurrency", type=int, default=1, help="sections in flight at once (default 1)")
    ap.add_argument("--reasoning-effort", choices=("low", "medium", "high"), help="gpt-oss reasoning level")
    ap.add_argument("--book-gold", action="store_true", help="with --db: score against the book's Key Terms")
    ap.add_argument("--label", default="", help="name of this run in the output")
    ap.add_argument("--prompt-bytes", type=int, help="override the setup role's prompt_bytes (config.toml)")
    args = ap.parse_args()
    if args.rescore:
        return rescore(args.rescore)

    profile = load_config().profile
    if args.prompt_bytes:  # how much of a long section the model sees, over the role's prompt_bytes
        setup = dataclasses.replace(profile.roles["setup"], prompt_bytes=args.prompt_bytes)
        profile = dataclasses.replace(profile, roles={**profile.roles, "setup": setup})
    budget = profile.roles["setup"].prompt_bytes
    port = int(profile.url_for("setup").rsplit(":", 1)[1].split("/")[0])
    thinking = None if args.thinking is None else args.thinking == "on"
    def new_client():
        return MeasuredClient(profile, args.temperature, thinking, args.reasoning_effort)

    golden = golden_sections()
    status = new_client().check()["setup"]
    if not status.ok:
        print(f"setup role not ready: {status.detail}")
        return 1
    cases = contexts(args, budget)
    gold = book_gold(args.db, [int(c.split()[-1]) for c, _ in cases]) if args.book_gold and args.db else {}

    def run(case):
        case_id, context = case
        client = new_client()  # one per section: its calls are this section's calls, also in parallel
        t0 = time.perf_counter()
        try:
            markup = markup_section(client, context)
            result, error = asdict(markup), None
        except (MarkupError, ModelError) as e:
            result, error = None, str(e)
        r = {"id": case_id, "title": context.title, "seconds": time.perf_counter() - t0,
             "started": t0, "attempts": len(client.calls), "ok": error is None, "error": error,
             "calls": client.calls, "markup": result}
        r["quality"] = quality(r, golden)
        if gold:
            excerpt = build_section_messages(context, budget)[0][1]["content"].split("Source text:\n", 1)[-1]
            r["book"] = book_quality(result, gold.get(int(case_id.split()[-1])), excerpt)
            r["section_chars"], r["excerpt_chars"] = len(context.text), len(excerpt)
        gen = [c["gen_tok_s"] for c in client.calls if c.get("gen_tok_s")]
        print(f"{case_id:<22} {'ok ' if r['ok'] else 'ERR'} {r['seconds']:6.1f}s  attempts {r['attempts']}  "
              f"in {sum(c.get('prompt_tokens') or 0 for c in client.calls):5d} tok  "
              f"out {sum(c.get('completion_tokens') or 0 for c in client.calls):5d} tok  "
              f"{(statistics.mean(gen) if gen else 0):4.1f} tok/s" + (f"  {error}" if error else ""), flush=True)
        return r

    wall0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        futures = [pool.submit(run, c) for c in cases]
        peak = 0.0
        while not all(f.done() for f in futures):
            peak = max(peak, server_footprint_mb(port) or 0.0)
            time.sleep(2)
        rows = [f.result() for f in futures]
    wall = time.perf_counter() - wall0
    peak = max(peak, server_footprint_mb(port) or 0.0)

    secs = [r["seconds"] for r in rows]
    first_invalid = sum(1 for r in rows if r["attempts"] > 1 or not r["ok"])
    gen = [c["gen_tok_s"] for r in rows for c in r["calls"] if c.get("gen_tok_s")]
    print(f"\nsections {len(rows)}   ok {sum(r['ok'] for r in rows)}   "
          f"first-attempt invalid {first_invalid}/{len(rows)}   failed {sum(not r['ok'] for r in rows)}")
    print(f"seconds/section p50 {statistics.median(secs):.1f}   max {max(secs):.1f}   "
          f"generation {statistics.mean(gen) if gen else 0:.1f} tok/s   server peak {peak:.0f} MB")
    print(f"wall {wall:.1f}s for {len(rows)} sections at concurrency {args.concurrency}   "
          f"throughput {len(rows) / wall * 60:.2f} sections/min   {wall / max(1, len(rows)):.1f} s/section effective")
    print(quality_line([r["quality"] for r in rows if r["quality"]]))
    if gold:
        print(book_line([r["book"] for r in rows if r.get("book")]))
    if args.out:
        args.out.write_text(json.dumps({"label": args.label, "concurrency": args.concurrency, "wall": wall,
                                        "peak_mb": peak, "rows": rows}, indent=2, ensure_ascii=False),
                            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
