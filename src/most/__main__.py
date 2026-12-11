"""Command line: python -m most <command>.

check   — which model roles are reachable on the current profile
ingest  — load a PDF into the library
book-terms — read bold terms and Key Terms lists from the library's PDFs (libraries ingested earlier)
rechunk — cut the library's chunks at section headings again and embed what the index of the profile's
          embedding model lacks (libraries ingested before P9 were cut at page breaks; a new model: all of it)
search  — sections most similar to a text (raw similarity, no rules)
probe   — run the engine on a post: decision, rules, top sections
eval    — engine cases/sweep or model-level Library retrieval metrics
export  — write the library (books, markup, vectors, reading state) to a cogito-library zip
import  — add a cogito-library zip to this library (the same book is replaced)
screen  — the eyes on a picture file: posts on it (VLM of the profile, or Windows OCR) and the engine's decision
live    — the eyes live: frames of a known feed in front (page content only, in memory), decisions printed
vibe    — describe how each subject is studied (the profile's vibe role, else its markup model), embed it, print the
          closest subjects; a description the person wrote stays (library/vibe.py)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from most.config import ConfigError, load_config
from most.models.client import ModelClient, ModelError, make_embedder
from most.models.fake import FakeEmbedder
from most.store.db import data_dir, open_db
from most.store.index import VectorIndex
from most.resources import resource


def _cmd_check(args) -> int:
    cfg = load_config()
    print(f"profile: {cfg.profile.name}")
    emb = make_embedder(cfg.profile)
    if isinstance(emb, FakeEmbedder):
        print(f"  embed   ok    {emb.model_id} (fake, offline)")
        return 0
    status = ModelClient(cfg.profile).check()
    for role, st in status.items():
        print(f"  {role:<7} {'ok' if st.ok else 'FAIL':<5} {st.model}: {st.detail}")
    return 0 if all(s.ok for s in status.values()) else 1


def _cmd_ingest(args) -> int:
    from most.library.ingest import IngestError, ingest_folder, ingest_path

    cfg = load_config()
    emb = make_embedder(cfg.profile)
    db = open_db()
    idx = VectorIndex(data_dir(), emb.model_id, emb.dimensions)

    def progress(step, done, total):
        print(f"  {step:<9} {done}/{total}", end="\r", flush=True)

    try:
        if Path(args.pdf).is_dir():
            rep = ingest_folder(Path(args.pdf), args.subject, db, emb, idx, on_progress=progress)
            for path, why in rep.skipped:
                print(f"\nskipped {path}: {why}", file=sys.stderr)
            print(f"\nfolder: {len(rep.added)} files ready, {len(rep.skipped)} skipped (embed model {emb.model_id})")
            return 0
        mid = ingest_path(Path(args.pdf), args.subject, db, emb, idx, on_progress=progress)
    except IngestError as e:
        print(f"\nrejected: {e}", file=sys.stderr)
        return 2
    except ModelError as e:
        print(f"\nmodel error: {e}\nRun the same command again to resume.", file=sys.stderr)
        return 3
    n_sec = db.execute("select count(*) from section where material_id = ?", (mid,)).fetchone()[0]
    n_chunk = db.execute("select count(*) from chunk c join section s on s.id = c.section_id "
                         "where s.material_id = ?", (mid,)).fetchone()[0]
    print(f"\nmaterial {mid}: ready — {n_sec} sections, {n_chunk} chunks (embed model {emb.model_id})")
    return 0


def _cmd_export(args) -> int:
    from most.library.bundle import BundleError, export_library

    db = open_db()
    mats = set(args.material or [])
    for name in args.subject or []:
        found = [r[0] for r in db.execute("select m.id from material m join subject s on s.id = m.subject_id "
                                          "where s.name = ?", (name,))]
        if not found:
            print(f"no subject {name!r}", file=sys.stderr)
            return 2
        mats |= set(found)
    try:
        rep = export_library(db, data_dir(), Path(args.out), mats or None)
    except BundleError as e:
        print(f"export failed: {e}", file=sys.stderr)
        return 2
    n = len(rep.materials)
    print(f"{rep.path}: {n} book{'s' if n != 1 else ''} ({', '.join(rep.materials)}); "
          f"vectors of {', '.join(rep.models) or 'no model'}")
    for title in rep.missing_files:
        print(f"  without its file (moved or deleted): {title}", file=sys.stderr)
    return 0


def _cmd_import(args) -> int:
    from most.library.bundle import BundleError, import_library

    cfg = load_config()
    emb = make_embedder(cfg.profile)
    db = open_db()
    idx = VectorIndex(data_dir(), emb.model_id, emb.dimensions)
    try:
        rep = import_library(db, data_dir(), Path(args.file), emb, idx)
    except BundleError as e:
        print(f"import failed: {e}", file=sys.stderr)
        return 2
    print(f"added {len(rep.added)}, replaced {len(rep.replaced)}: {', '.join(rep.added + rep.replaced)}")
    if rep.needs_embedding:
        print(f"vectors for {emb.model_id} are missing: start its model server and import the file again "
              f"(markup is already here)", file=sys.stderr)
    return 0


def _cmd_screen(args) -> int:
    from PIL import Image

    from most.runtime import Runtime
    from most.screen.analyze import analyze_frame

    rt = Runtime.open()
    vlm = None
    if not args.ocr_only and "vlm" in rt.cfg.profile.roles and not rt.cfg.profile.base_url.startswith("fake://"):
        from most.screen.vlm import describe_screen
        client = ModelClient(rt.cfg.profile)
        vlm = lambda data, w, h: describe_screen(client, data, w, h)  # noqa: E731
    ocr = None
    if sys.platform == "win32":
        from most.screen.ocr import read_lines
        ocr = read_lines
    with Image.open(args.image) as img:
        frame = img.convert("RGB")
    r = analyze_frame(frame, rt.engine, rt.state(), vlm=vlm, ocr=ocr)
    print(f"source: {r.source}" + (f"  (vlm: {r.error})" if r.error else "") + "  " +
          "  ".join(f"{k} {v * 1000:.0f} ms" for k, v in r.timings.items()))
    if r.screen is None:
        print("nothing seen")
        return 0
    for i, (item, d) in enumerate(zip(r.items, r.screen.items)):
        mark = "->" if i == r.screen.item else "  "
        top = d.trace.top[0] if d.trace.top else None
        best = f"{top.title} (z {top.z:.2f}, e {top.e:.2f})" if top else "-"
        box = f"{item.box.x},{item.box.y} {item.box.w}x{item.box.h}" if item.box else "-"
        print(f"{mark} [{box}] {d.action:<4} {d.reason:<17} {best}  | {item.text_seen[:80]}")
    print(f"decision: {r.screen.decision.action} ({r.screen.decision.reason})")
    return 0


def _cmd_live(args) -> int:
    import time as _time

    from most.live.kind import classify
    from most.live.loop import Loop
    from most.live.windows import ScrollHook, foreground, grab, page_links
    from most.runtime import Runtime
    from most.screen.analyze import analyze_frame
    from most.screen.ocr import read_lines
    from most.screen.tree import TREE_SCREENS, tree_items

    rt = Runtime.open()
    vlm = None
    if not args.ocr_only and "vlm" in rt.cfg.profile.roles and not rt.cfg.profile.base_url.startswith("fake://"):
        from most.screen.vlm import describe_screen
        client = ModelClient(rt.cfg.profile)
        vlm = lambda data, w, h: describe_screen(client, data, w, h)  # noqa: E731

    def shot(fg):
        """A frame of the page and, on a screen read from the tree, its cards - both at the same moment."""
        image = grab(fg)
        if image is None:
            return None
        s = classify(fg.process, fg.title, fg.url)
        links = page_links(fg) if (s.app, s.kind) in TREE_SCREENS else None
        return image, tree_items(s, links, fg.content)

    def analyze(frame, screen):
        image, tree = frame
        return analyze_frame(image, rt.engine, rt.state(), vlm=vlm, ocr=read_lines, tree=tree)

    def shown(r, screen):
        t = _time.strftime("%H:%M:%S")
        if r.screen is None:
            print(f"{t} {screen.app}/{screen.kind}: nothing seen ({r.source})", flush=True)
            return
        d, item = r.screen.decision, r.items[r.screen.item] if r.screen.item is not None else None
        top = d.trace.top[0].title if d.trace.top else "-"
        print(f"{t} {screen.app}/{screen.kind}: {len(r.items)} posts by {r.source} "
              f"({', '.join(f'{k} {v:.1f}s' for k, v in r.timings.items())}) -> {d.action} {d.reason}, {top}"
              + (f" | {item.text_seen[:70]}" if item else ""), flush=True)

    def screen_changed(s):
        print(f"{_time.strftime('%H:%M:%S')} {'eyes open: ' + s.app + '/' + s.kind if s.eyes else 'eyes closed: ' + s.mode}",
              flush=True)

    loop = Loop(where=foreground, grab=shot, analyze=analyze, on_result=shown, on_screen=screen_changed)
    hook = ScrollHook().start()
    end = _time.monotonic() + args.seconds
    print(f"live for {args.seconds:.0f} s (Ctrl+C to stop); eyes: {'VLM + OCR' if vlm else 'OCR'}, YouTube grids from the browser's tree; frames stay in memory",
          flush=True)
    try:
        while _time.monotonic() < end:
            for _ in hook.events():
                loop.scrolled()
            loop.tick()
            _time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        hook.stop()
    return 0


def _vibe_client(profile):
    return ModelClient(profile)


def _cmd_vibe(args) -> int:
    """A pass over the subjects after their markup: the vibe's own model (gpt-oss-20b low) writes it, and on 16 GB
    or 24 GB it cannot run next to the 27B — swap the servers, then run this."""
    from most.library.markup import MarkupError
    from most.library.vibe import embed_vibes, generate_vibe, subject_similarity, vibe_role

    cfg = load_config()
    role = vibe_role(cfg.profile.roles)
    client = _vibe_client(cfg.profile)
    if not client.serves(role):
        want = cfg.profile.roles[role].model if role in cfg.profile.roles else "(no setup or vibe role)"
        print(f"the {role} role's model {want} is not loaded on its server: start it first "
              f"(Mac: MOST_SETUP_CPU_MOE=4 scripts/run-gpt-oss-setup-mac.sh)", file=sys.stderr)
        return 3
    db = open_db()
    rows = db.execute("select id, name from subject where (? is null or id = ?) order by id",
                      (args.subject, args.subject)).fetchall()
    for sid, name in rows:
        try:
            text = generate_vibe(db, client, sid, force=args.force, role=role)
        except (MarkupError, ModelError) as e:
            print(f"{name}: failed: {e}", file=sys.stderr)
            continue
        print(f"{name}: " + ("described" if text else "kept (written by the person, or no material yet)"))
    emb = make_embedder(cfg.profile)
    idx = VectorIndex(data_dir(), emb.model_id, emb.dimensions)
    try:
        embed_vibes(db, emb, idx)
    except ModelError as e:
        print(f"vectors on the next refresh (embed server: {e})", file=sys.stderr)
        return 0
    table = subject_similarity(db, idx, cfg.library.vibe_weight)
    names = [s["name"] for s in table["subjects"]]
    for i, name in enumerate(names):
        others = sorted(((v, names[j]) for j, v in enumerate(table["combined"][i]) if j != i and v is not None),
                        reverse=True)
        print(f"  {name}: closest " + ", ".join(f"{n} {v:.2f}" for v, n in others[:3]))
    return 0


def _cmd_book_terms(args) -> int:
    """Libraries ingested before book terms existed: read bold terms and Key Terms from their PDFs."""
    import time

    import pymupdf

    from most.library.book_terms import save_book_terms

    db = open_db()
    rows = db.execute("select id, path, title from material where kind = 'pdf' and (? is null or id = ?) "
                      "order by id", (args.material, args.material)).fetchall()
    for mid, path, title in rows:
        if not Path(path).exists():
            print(f"material {mid} ({title}): file missing, skipped: {path}", file=sys.stderr)
            continue
        t0 = time.perf_counter()
        with pymupdf.open(path) as doc:
            found = save_book_terms(db, mid, doc)
        n = db.execute("select count(*) from term t join section s on s.id = t.section_id "
                       "where s.material_id = ? and t.source = 'book'", (mid,)).fetchone()[0]
        print(f"material {mid} ({title}): {n} book terms in {len(found.by_section)} sections, "
              f"{sum(len(v) for v in found.glossary.values())} from Key Terms lists, "
              f"{time.perf_counter() - t0:.1f} s")
    return 0


def _cmd_rechunk(args) -> int:
    """Libraries ingested before P9 were cut at page breaks: most sections began with the end of the previous
    one. Cut them at headings again; only the sections that change get new chunks and new vectors. Then the
    index of the profile's embedding model gets whatever it lacks: after a switch of the model (Qwen3-Embedding
    to EmbeddingGemma, 2026-12-10) that is every chunk, summary and section vector."""
    from most.library.ingest import rechunk_material, refresh_library

    cfg = load_config()
    emb = make_embedder(cfg.profile)
    try:  # before any write: new chunks without vectors would drop out of search
        emb.embed_docs(["check"], ["check"])
    except ModelError as e:
        print(f"embed server unreachable, nothing changed: {e}", file=sys.stderr)
        return 3
    db = open_db()
    idx = VectorIndex(data_dir(), emb.model_id, emb.dimensions)
    rows = db.execute("select id, path, title from material where (? is null or id = ?) order by id",
                      (args.material, args.material)).fetchall()
    total = 0
    for mid, path, title in rows:
        if not Path(path).exists():
            print(f"material {mid} ({title}): file missing, skipped: {path}", file=sys.stderr)
            continue
        changed = rechunk_material(db, mid)
        total += changed
        n = db.execute("select count(*) from chunk c join section s on s.id = c.section_id "
                       "where s.material_id = ?", (mid,)).fetchone()[0]
        print(f"material {mid} ({title}): {changed} sections re-cut, {n} chunks")
    def progress(step, done, total_):
        print(f"  {step:<9} {done}/{total_}", end="\r", flush=True)
    if not refresh_library(db, emb, idx, progress):  # embeds only what this model's index lacks
        print("\nembed server stopped answering: run `most rechunk` again to embed the new chunks",
              file=sys.stderr)
        return 3
    print()
    print(f"library: {total} sections re-cut (embed model {emb.model_id})")
    return 0


def _cmd_search(args) -> int:
    import numpy as np

    from most.engine.retrieve import retrieve
    from most.engine.types import Post
    from most.runtime import Runtime

    rt = Runtime.open()
    if rt.snapshot.n == 0:
        print("library is empty — run `most ingest` first", file=sys.stderr)
        return 1
    r = retrieve(Post(args.text), rt.snapshot, rt.embedder, rt.engine.params)
    for i in np.argsort(-r.s)[:args.k]:
        ci = r.best_chunk[i]
        page = rt.snapshot.chunk_pages[ci] if ci >= 0 else "-"
        print(f"{r.s[i]:6.3f}  p.{page:<4} {rt.snapshot.titles[i]}")
    return 0


def _cmd_probe(args) -> int:
    import json

    from most.engine.pipeline import decision_to_json
    from most.engine.types import Post
    from most.runtime import Runtime

    rt = Runtime.open()
    picked = rt.ids_by_title(args.at) if args.at else None
    post = Post(args.text, topic=args.topic or "", formulas=tuple(args.formula or ()))
    d = rt.engine.evaluate(post, rt.state(picked))
    if args.json:
        print(json.dumps(decision_to_json(d), ensure_ascii=False))
        return 0
    t = d.trace
    if d.action == "show":
        top = t.top[0]
        print(f"SHOW  {top.title}, p. {top.page}  (route {top.route}, e {top.e:.2f})")
    else:
        print(f"WAIT  {d.reason}")
    for rule in t.rules:
        print(f"  [{'x' if rule.passed else ' '}] {rule.name:<12} {rule.detail}")
    print("  top sections:      s      z     w      e  route")
    for sc in t.top[:5]:
        print(f"    {sc.title[:28]:<28} {sc.s:6.3f} {sc.z:6.2f} {sc.w:5.2f} {sc.e:6.2f}  {sc.route}")
    return 0


DEFAULT_CASES = resource("tests/golden/cases.toml", "golden/cases.toml")  # exists, in the checkout or the wheel (#56)
DEFAULT_RETRIEVAL_CASES = Path(__file__).resolve().parents[2] / "tests" / "golden" / "library" / "cases.toml"
DEFAULT_LIBRARY_CASES = resource("tests/golden/library/openstax_cs.toml", "golden/openstax_cs.toml")


def _cmd_eval(args) -> int:
    from most.eval.cases import load_cases, run_cases, sweep
    from most.runtime import Runtime

    if args.what in ("retrieval", "library"):
        from most.eval.retrieval import (load_library_cases, load_retrieval_set, run_library_retrieval,
                                         run_retrieval)

        if args.what == "library":  # the ingested library of MOST_DATA_DIR, scored per section
            rt = Runtime.open()
            cases = load_library_cases(Path(args.file or DEFAULT_LIBRARY_CASES), rt.snapshot.titles)
            report = run_library_retrieval(cases, rt.snapshot, rt.embedder)
        else:
            documents, cases = load_retrieval_set(Path(args.file or DEFAULT_RETRIEVAL_CASES))
            report = run_retrieval(documents, cases, make_embedder(load_config().profile))
        print(f"retrieval {len(report.results)} cases   recall@1 {report.recall1:.3f}   "
              f"recall@3 {report.recall3:.3f}   MRR {report.mrr:.3f}")
        print(f"index {report.index_seconds:.2f}s   query p50 {report.query_p50_ms:.0f}ms   "
              f"p95 {report.query_p95_ms:.0f}ms   trap-in-top3 {report.trap_top3_rate:.3f}")
        for tag, rate in report.by_tag.items():
            print(f"  {tag:<16} recall@3 {rate:.3f}")
        for result in report.results:
            if result.rank is None or result.rank > 3:
                top = ", ".join(f"{doc_id} {score:.3f}" for doc_id, score in result.top[:3])
                print(f"  FAIL {result.case.id}: expected {result.case.expect}; top: {top}")
        return 0

    rt = Runtime.open()
    cases = load_cases(Path(args.file or DEFAULT_CASES))
    if args.what == "sweep":
        rows = sweep(rt.snapshot, rt.embedder, cases, rt.engine.params, z_mins=args.z_min, deltas=args.delta,
                     recommender=rt.cfg.recommender)
        print("z_min  delta  hit@1  hit@3  false  trap-false")
        for r in rows:
            print(f"{r['z_min']:5.1f} {r['delta']:6.1f} {r['hit1']:6.2f} {r['hit3']:6.2f} "
                  f"{r['false_show_rate']:6.2f} {r['trap_false_rate']:9.2f}")
        return 0
    rep = run_cases(rt.engine, rt.snapshot, cases)
    print(f"recommender {rt.engine.recommender.name}   cases {len(rep.results)}   hit@1 {rep.hit1:.2f}   hit@3 {rep.hit3:.2f}   "
          f"false shows {rep.false_show_rate:.2f}")
    for tag, rate in rep.by_tag.items():
        print(f"  {tag:<10} {rate:.2f}")
    fails = [r for r in rep.results if not r.passed]
    if fails:
        print("failures:")
    for r in fails:
        top = ", ".join(f"{s.title} z{s.z:.1f}" for s in r.top[:3])
        print(f"  {r.case.id:<24} expected {r.case.expect!r}, got {r.got!r} ({r.reason}); top: {top}")
    return 0


def _cmd_serve(args) -> int:
    import uvicorn

    from most.api.app import create_app
    print(f"hub: http://127.0.0.1:{args.port}")
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="most")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="check model roles of the current profile")
    ing = sub.add_parser("ingest", help="load a PDF, a text/Markdown/code file or a folder into the library")
    ing.add_argument("pdf", metavar="path")
    ing.add_argument("--subject", required=True)
    bt = sub.add_parser("book-terms", help="read bold terms and Key Terms lists from the library's PDFs again")
    bt.add_argument("--material", type=int, help="only this material id")
    rc = sub.add_parser("rechunk", help="cut chunks at section headings again and embed what the index of the "
                                         "profile's embedding model lacks (all of it for a new model)")
    rc.add_argument("--material", type=int, help="only this material id")
    srch = sub.add_parser("search", help="sections most similar to a text")
    srch.add_argument("text")
    srch.add_argument("-k", type=int, default=5)
    prb = sub.add_parser("probe", help="run the engine on a post")
    prb.add_argument("text")
    prb.add_argument("--topic")
    prb.add_argument("--formula", action="append")
    prb.add_argument("--at", action="append", help="active section, by part of its title (repeatable)")
    prb.add_argument("--json", action="store_true")
    ev = sub.add_parser("eval", help="engine metrics on the case set")
    ev.add_argument("what", choices=["cases", "sweep", "retrieval", "library"])
    ev.add_argument("--file")
    ev.add_argument("--z-min", type=float, nargs="+", default=[1.5, 2.0, 2.5, 3.0, 3.5, 4.0],
                    help="sweep: thresholds to try (the run's own values come from config.toml or MOST_ENGINE)")
    ev.add_argument("--delta", type=float, nargs="+", default=[0.5, 1.0, 1.5, 2.0], help="sweep: peak margins to try")
    exp = sub.add_parser("export", help="write the library to a cogito-library zip")
    exp.add_argument("out")
    exp.add_argument("--subject", action="append", help="only books of this subject (repeatable)")
    exp.add_argument("--material", type=int, action="append", help="only this material id (repeatable)")
    imp = sub.add_parser("import", help="add a cogito-library zip to this library")
    imp.add_argument("file")
    scr = sub.add_parser("screen", help="the eyes on a picture file: posts on it and the decision")
    scr.add_argument("image")
    scr.add_argument("--ocr-only", action="store_true", help="skip the VLM even if the profile has one")
    liv = sub.add_parser("live", help="the eyes live on the feed in front; decisions printed")
    liv.add_argument("--seconds", type=float, default=120)
    liv.add_argument("--ocr-only", action="store_true", help="skip the VLM even if the profile has one")
    vb = sub.add_parser("vibe", help="describe how each subject is studied and print the closest subjects")
    vb.add_argument("--subject", type=int, help="only this subject id")
    vb.add_argument("--force", action="store_true", help="also over a description the person wrote")
    srv = sub.add_parser("serve", help="local API and hub on 127.0.0.1")
    srv.add_argument("--port", type=int, default=8765)
    args = p.parse_args(argv)
    try:
        return {"check": _cmd_check, "ingest": _cmd_ingest, "book-terms": _cmd_book_terms,
                "rechunk": _cmd_rechunk, "search": _cmd_search,
                "probe": _cmd_probe, "eval": _cmd_eval, "serve": _cmd_serve,
                "export": _cmd_export, "import": _cmd_import, "screen": _cmd_screen,
                "live": _cmd_live, "vibe": _cmd_vibe}[args.cmd](args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
