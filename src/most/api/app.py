"""Local API for the hub (docs/4-dev-plan.md, TU1.1). Listens on 127.0.0.1 only.

Serves the built hub (hub/dist) at "/" when it exists.
"""
from __future__ import annotations

import dataclasses
import hashlib
import shutil
import threading
import uuid
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from most.config import EngineParams
from most.engine.pipeline import Engine, decision_to_json
from most.engine.recommend import make_recommender
from most.library.ingest import is_service, set_section_kind
from most.library.textfiles import text_kind
from most.engine.comment import Commenter
from most.library.markup import MarkupError
from most.library.markup_service import LibraryMarkup, collect_tasks, job_data
from most.library.markup_store import section_data
from most.models.client import ModelClient, ModelError
from most.engine.types import Post
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from most.runtime import Runtime
from most.store.db import data_dir, open_db
from most.resources import resource

HUB_DIST = resource("hub/dist", "hub")  # the built hub: in the checkout, or the copy in the wheel (#57)


class HubFiles(StaticFiles):
    """The built hub. The page is revalidated on every load, so a rebuilt hub shows at once (before, the browser kept
    an old index.html and ran the previous build); files under assets/ carry a hash in their name and are cached."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        resp = super().file_response(full_path, stat_result, scope, status_code)
        name = Path(full_path).as_posix()
        resp.headers["Cache-Control"] = ("public, max-age=31536000, immutable" if "/assets/" in name
                                         else "no-cache")
        return resp


class ProbeIn(BaseModel):
    text: str
    topic: str = ""
    formulas: list[str] = []
    active: list[int] | None = None
    params: dict | None = None


class FeedCardsIn(BaseModel):
    titles: list[str]


class CommentIn(BaseModel):
    text: str
    section_id: int
    chunk_id: int | None = None


class ActiveIn(BaseModel):
    ids: list[int]


class MarkupIn(BaseModel):
    force: bool = False


class TermIn(BaseModel):
    term: str = Field(min_length=1)
    weight: float = Field(ge=0, allow_inf_nan=False)


class ReadingIn(BaseModel):
    material_id: int
    page: int = Field(ge=1)


class SectionIn(BaseModel):
    kind: Literal["content", "service"] | None  # null: the title rule decides


class TaskIn(BaseModel):
    status: Literal["todo", "doing", "done"]


class SectionStatusIn(BaseModel):
    status: Literal["open", "done"]


class SubjectIn(BaseModel):
    vibe: Literal["heavy", "light"] | None = None
    plan_text: str | None = None
    vibe_text: str | None = Field(None, max_length=2000)  # how the subject is studied (library/vibe.py)


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1)


def _params_from(base: EngineParams, override: dict | None) -> EngineParams:
    if not override:
        return base
    known = {f.name for f in dataclasses.fields(EngineParams)}
    bad = set(override) - known
    if bad:
        raise HTTPException(422, f"unknown params: {sorted(bad)}")
    try:
        return dataclasses.replace(base, **override)
    except ValueError as e:  # the server keeps its old params (docs/bugs.md #13)
        raise HTTPException(422, str(e)) from e


def create_app(*, setup=None, comment=None) -> FastAPI:
    rt = Runtime.open()
    model_http = None
    profile = rt.cfg.profile
    loopback = {"localhost", "127.0.0.1", "::1"}

    def gets_library_text(role: str) -> bool:
        """The profile says whether the library's text may go to its servers (`library_text`, #65); without it, only
        to a server on this machine. Never the profile's name: renamed, it would change what leaves the machine."""
        if profile.library_text is not None:
            return profile.library_text
        return urlsplit(profile.url_for(role)).hostname in loopback

    if setup is None and "setup" in profile.roles and gets_library_text("setup"):
        model_http = httpx.Client()
        setup = ModelClient(profile, model_http)
    # The comment (M8): the role's client - the 4090's 35B through the tunnel; none: the overlay keeps its quote.
    if comment is None and "comment" in profile.roles and gets_library_text("comment"):
        comment = ModelClient(profile, model_http or httpx.Client())
        model_http = model_http or comment.http
    commenter = Commenter(comment)
    index_lock = threading.Lock()
    local_index = isinstance(rt.embedder, FakeEmbedder) or gets_library_text("embed")
    markup = LibraryMarkup(rt, setup, index_lock, local_index=local_index)

    @asynccontextmanager
    async def lifespan(app):
        markup.start()
        try:
            yield
        finally:
            markup.close()
            if model_http is not None:
                model_http.close()

    app = FastAPI(title="Cogito", lifespan=lifespan)
    app.state.rt = rt
    # The eyes (M4): the VLM of the profile and Windows OCR, when this machine has them. Tests replace these.
    app.state.screen_vlm = _screen_vlm(rt)
    app.state.screen_ocr = _screen_ocr()
    jobs: dict[str, dict] = {}
    lock = threading.Lock()

    def role_status(role: str) -> dict:
        """The truth about one model role: configured, running (its server answers with its model), how to start it.
        The hub shows this instead of the configuration: a stopped server is never "real"."""
        cfg = rt.cfg.profile.roles.get(role)
        given = role != "embed" and setup is not None and cfg is None  # a markup client handed to create_app
        out = {"role": role, "configured": cfg is not None or given, "ok": False, "model": cfg.model if cfg else "",
               "detail": "not in this profile", "start": cfg.start if cfg else ""}
        if not out["configured"]:
            return out
        if role == "embed":
            client = rt.embedder
            if isinstance(client, FakeEmbedder):
                return {**out, "ok": True, "detail": "fake embedder (tests and the UI without models)"}
        elif setup is None:
            return {**out, "detail": "markup from the hub is off: this profile keeps the library's text from its "
                                     "servers (library_text in config.toml)"}
        else:
            client = setup
        probe = getattr(client, "probe", None)
        ok, detail = probe(role, timeout=2.0) if probe else (True, "running")
        if not ok and out["start"]:
            detail += f"; start it: {out['start']}"
        return {**out, "ok": ok, "detail": detail}

    def comment_state() -> str:
        if comment is None:
            return "stub"
        probe = getattr(comment, "probe", None)
        return "real" if (probe("comment", timeout=2.0)[0] if probe else True) else "offline"

    def markup_running() -> bool:
        return setup is not None and role_status("setup")["ok"]

    def capabilities() -> dict:
        embed = role_status("embed")
        markup_state = "stub" if setup is None else ("real" if markup_running() else "offline")
        return {"embed": "fake" if isinstance(rt.embedder, FakeEmbedder) else ("real" if embed["ok"] else "offline"),
                "embed_model_id": rt.embedder.model_id, "embed_dimensions": rt.embedder.dimensions,
                "recommender": rt.engine.recommender.name, "vlm": "real" if app.state.screen_vlm else "stub",
                "ocr": "windows" if app.state.screen_ocr else "none",
                "comment": comment_state(), "markup": markup_state,
                "live": "stub", "reader": "embedpdf", "profile": rt.cfg.profile.name}

    @app.get("/api/status")
    def status():
        """Each model role right now: configured, running, what is wrong and how to start it."""
        from most.library.vibe import vibe_role

        vibe = vibe_role(rt.cfg.profile.roles)
        return {"embed": role_status("embed"), "setup": role_status("setup"), "vibe": {**role_status(vibe), "role": vibe}}

    @app.get("/health")
    def health():
        return {"ok": True, "profile": rt.cfg.profile.name, "sections": int(rt.snapshot.n)}

    @app.get("/api/capabilities")
    def caps():
        return capabilities()

    # ---------- library ----------
    @app.get("/api/library")
    def library():
        # Five reads, however many books (code review: two per book before), put together by id.
        db = rt.db
        counts = dict(db.execute("select section_id, count(*) from chunk group by section_id").fetchall())
        latest = dict(db.execute("select target_id, max(id) from job where kind = 'markup' group by target_id").fetchall())
        sections: dict[int, list] = {}
        for x in db.execute("select id, material_id, title, level, page_from, page_to, status, source, kind, overview "
                            "from section order by material_id, ord"):
            sections.setdefault(x["material_id"], []).append(
                {"id": x["id"], "title": x["title"], "level": x["level"], "page_from": x["page_from"],
                 "page_to": x["page_to"], "status": x["status"], "source": x["source"],
                 "chunks": counts.get(x["id"], 0), "kind": x["kind"], "service": is_service(x["kind"], x["title"]),
                 "overview": bool(x["overview"])})
        materials: dict[int, list] = {}
        for m in db.execute("select id, subject_id, title, kind, status, error, path from material order by id"):
            materials.setdefault(m["subject_id"], []).append(
                {"id": m["id"], "title": m["title"], "kind": m["kind"], "status": m["status"], "error": m["error"],
                 "markup_job_id": latest.get(m["id"]), "file": Path(m["path"]).name,
                 "sections": sections.get(m["id"], [])})
        return {"subjects": [{"id": s["id"], "name": s["name"], "materials": materials.get(s["id"], [])}
                             for s in db.execute("select id, name from subject order by name")]}

    # ---------- library export / import (owner, 2026-12-10) ----------
    @app.get("/api/library/export")
    def library_export(material: list[int] | None = Query(None)):  # ?material=1&material=2 (docs/bugs.md #47)
        """The whole library (or the given materials) as a cogito-library zip to download."""
        import time as _time
        from most.library.bundle import BundleError, export_library
        name = f"cogito-library-{_time.strftime('%Y%m%d-%H%M')}.zip"
        out = data_dir() / "exports" / f"{uuid.uuid4().hex[:8]}-{name}"  # two exports in one minute do not clash
        try:
            export_library(rt.db, data_dir(), out, set(material) if material else None)
        except BundleError as e:
            raise HTTPException(422, str(e)) from e
        from starlette.background import BackgroundTask
        return FileResponse(out, media_type="application/zip", filename=name,
                            background=BackgroundTask(out.unlink, missing_ok=True))  # no copy stays on the server

    @app.post("/api/library/import")
    def library_import(file: UploadFile = File(...)):
        """Add a cogito-library zip to this library; the same book is replaced. Then the engine reloads."""
        from most.library.bundle import BundleError, import_library
        store = data_dir() / "exports"
        store.mkdir(parents=True, exist_ok=True)
        tmp = store / f"import-{uuid.uuid4().hex}.zip"
        with open(tmp, "wb") as out:
            shutil.copyfileobj(file.file, out)
        try:
            rep = import_library(rt.db, data_dir(), tmp, rt.embedder, rt.index)
        except BundleError as e:
            raise HTTPException(422, str(e)) from e
        finally:
            tmp.unlink(missing_ok=True)
        rt.reload()
        return {"added": rep.added, "replaced": rep.replaced, "models": rep.models,
                "needs_embedding": rep.needs_embedding, "embed_model": rt.embedder.model_id}

    @app.post("/api/materials", status_code=202)
    def add_material(file: UploadFile = File(...), subject: str = Form(...), homework: bool = Form(False)):
        store = data_dir() / "materials"
        store.mkdir(parents=True, exist_ok=True)
        suffix = Path(file.filename or "material.pdf").suffix.lower() or ".pdf"
        if suffix != ".pdf" and text_kind(suffix) is None:
            raise HTTPException(415, "Supported: PDF, Markdown, text and code files.")
        tmp = store / f"upload-{uuid.uuid4().hex}{suffix}"
        sha = hashlib.sha256()
        with open(tmp, "wb") as out:  # hashed while it is copied: the ingest does not read it again for that
            for block in iter(lambda: file.file.read(1 << 20), b""):
                sha.update(block)
                out.write(block)
        digest = sha.hexdigest()
        stem = "".join(c for c in Path(file.filename or "material").stem if c.isalnum() or c in " -_")[:60] or "material"
        dest = store / f"{stem}-{digest[:16]}{suffix}"
        tmp.replace(dest)
        job_id = uuid.uuid4().hex[:12]
        with lock:
            jobs[job_id] = {"id": job_id, "state": "running", "step": "queued", "done": 0, "total": 0,
                            "error": None, "material_id": None, "file": file.filename}

        def work():
            from most.library.ingest import ingest_path

            con = open_db()

            def progress(step, done, total):
                with lock:
                    jobs[job_id].update(step=step, done=done, total=total)
            try:
                with index_lock:
                    mid = ingest_path(dest, subject.strip() or "Unsorted", con, rt.embedder, rt.index, progress,
                                      name=Path(file.filename or dest.name).name, digest=digest)
                    rt.reload()
                if homework:
                    with con:
                        con.execute("update material set homework=1 where id=?", (mid,))
                collect_tasks(con, mid)
                # queued only with the markup server up: else every section would fail; the button starts it later
                markup_id = markup.enqueue(mid) if markup_running() else None
                with lock:
                    jobs[job_id].update(state="done", material_id=mid, markup_job_id=markup_id)
            except Exception as e:  # noqa: BLE001 — reported to the hub
                # a refused file (a scan without text, docs/bugs.md #58) does not stay in materials/ — unless a book
                # here already uses it: the same file uploaded twice lands on the same name
                if not con.execute("select 1 from material where path = ?", (str(dest),)).fetchone():
                    dest.unlink(missing_ok=True)
                with lock:
                    jobs[job_id].update(state="error", error=str(e))
            finally:
                con.close()

        threading.Thread(target=work, daemon=True).start()
        return {"job_id": job_id}

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        with lock:
            if job_id not in jobs:
                raise HTTPException(404, "no such job")
            return dict(jobs[job_id])

    @app.get("/api/materials/{mid}/file")
    def material_file(mid: int):
        row = rt.db.execute("select path, kind from material where id = ?", (mid,)).fetchone()
        if not row or not Path(row[0]).exists():
            raise HTTPException(404, "no such material")
        media = "application/pdf" if row[1] == "pdf" else "text/plain; charset=utf-8"
        return FileResponse(row[0], media_type=media)

    @app.get("/api/sections/{sid}")
    def section(sid: int):
        db = rt.db
        s = db.execute("select * from section where id = ?", (sid,)).fetchone()
        if not s:
            raise HTTPException(404, "no such section")
        chunks = [dict(id=r["id"], page=r["page"], text=r["text"], tokens=r["tokens"])
                  for r in db.execute("select * from chunk where section_id = ? order by id", (sid,))]
        terms = [dict(term=r["term"], weight=r["weight"], source=r["source"])
                 for r in db.execute("select term, weight, source from term where section_id = ? order by weight desc", (sid,))]
        snap = rt.snapshot
        pos = {int(x): i for i, x in enumerate(snap.section_ids)}
        i = pos.get(sid)
        return {"id": sid, "title": s["title"], "material_id": s["material_id"], "page_from": s["page_from"],
                "page_to": s["page_to"], "source": s["source"], "status": s["status"], "chunks": chunks, "terms": terms,
                "kind": s["kind"], "service": is_service(s["kind"], s["title"]),
                "mu": float(snap.mu[i]) if i is not None else None, "sigma": float(snap.sigma[i]) if i is not None else None,
                "markup": section_data(db, s)}

    @app.get("/api/graph")
    def graph(material: int | None = None, related: bool = False):
        """Sections and their edges for the hub's Graph screen: embed (similar), prereq (a needs b), same_method."""
        db = rt.db
        rows = db.execute("with selected as (select id from section where material_id = ?), "
                          "visible as (select id from selected "
                          "union select b from edge_sim join selected on a = id where ? "
                          "union select a from edge_sim join selected on b = id where ?) "
                          "select s.id, s.title, s.material_id, m.title as material, s.ord, s.level, s.page_from, "
                          "s.kind, s.markup, (select count(*) from chunk c where c.section_id = s.id) as chunks "
                          "from section s join material m on m.id = s.material_id "
                          "where ? is null or s.id in (select id from visible) order by s.material_id, s.ord, s.id",
                          (material, related, related, material))
        nodes = [{"id": r["id"], "title": r["title"], "material_id": r["material_id"], "material": r["material"],
                  "ord": r["ord"], "level": r["level"], "page_from": r["page_from"], "chunks": r["chunks"],
                  "service": is_service(r["kind"], r["title"]), "markup": r["markup"] == "done"} for r in rows]
        ids = {n["id"] for n in nodes}
        selected = {n["id"] for n in nodes if material is None or n["material_id"] == material}
        edges = [{"a": a, "b": b, "kind": kind, "weight": float(w)}
                 for a, b, kind, w in db.execute("select a, b, kind, weight from edge_sim order by kind, a, b")
                 if a in ids and b in ids and (a in selected or b in selected)]
        return {"nodes": nodes, "edges": edges}

    @app.patch("/api/sections/{sid}")
    def edit_section(sid: int, body: SectionIn):
        """The user overrides the service rule (A2): service sections stay in the reader, never matched."""
        with index_lock, closing(open_db()) as db:
            try:
                refreshed = set_section_kind(db, sid, body.kind, rt.embedder, rt.index, refresh=local_index)
            except LookupError:
                raise HTTPException(404, "no such section") from None
            except FileNotFoundError:
                raise HTTPException(409, "The material's PDF is missing; the section cannot be chunked.") from None
            title = db.execute("select title from section where id = ?", (sid,)).fetchone()[0]
            if refreshed:
                rt.reload()
        return {"id": sid, "kind": body.kind, "service": is_service(body.kind, title), "refreshed": refreshed}

    @app.patch("/api/sections/{sid}/status")
    def mark_section(sid: int, body: SectionStatusIn):
        """Done, or open again (owner, 2026-12-11): each chapter by itself, in any order, no cascade to its neighbours
        and no «book read»; a done chapter is never shown (the engine bans status 'done')."""
        with index_lock, closing(open_db()) as db:
            with db:
                updated = db.execute("update section set status = ? where id = ?", (body.status, sid))
            if not updated.rowcount:
                raise HTTPException(404, "no such section")
            rt.reload()
        return {"id": sid, "status": body.status}

    def require_setup():
        if setup is None:
            raise HTTPException(503, "Markup model is not configured.")

    @app.post("/api/materials/{mid}/markup", status_code=202)
    def start_markup(mid: int, body: MarkupIn = MarkupIn()):
        row = rt.db.execute("select status from material where id=?", (mid,)).fetchone()
        if not row:
            raise HTTPException(404, "no such material")
        if row[0] != "ready":
            raise HTTPException(409, "Material is still loading.")
        require_setup()
        state = role_status("setup")
        if not state["ok"]:
            raise HTTPException(503, f"The markup model {state['model']} is not running: {state['detail']}.")
        return {"job_id": markup.enqueue(mid, force=body.force)}

    @app.get("/api/markup/jobs/{job_id}")
    def markup_job(job_id: int):
        job = job_data(rt.db, job_id)
        if job is None:
            raise HTTPException(404, "no such markup job")
        return job

    @app.post("/api/markup/jobs/{job_id}/retry", status_code=202)
    def retry_markup(job_id: int):
        job = markup_job(job_id)
        require_setup()
        if job["state"] != "done" or not job["failed"]:
            raise HTTPException(409, "No failed sections to retry.")
        return {"job_id": markup.enqueue(job["material_id"], failed_job=job_id)}

    @app.post("/api/markup/jobs/{job_id}/cancel")
    def cancel_markup(job_id: int):
        markup_job(job_id)
        with closing(open_db()) as db, db:
            cancelled = db.execute(
                "update job set step='cancelled' where id=? and step in ('queued','working')", (job_id,)
            ).rowcount
            if cancelled:
                db.execute("update markup_job_section set state='cancelled' where job_id=? "
                           "and state in ('queued','working')", (job_id,))
        return markup_job(job_id)

    @app.post("/api/library/refresh")
    def refresh_markup_index():
        return {"refreshed": markup.refresh()}

    @app.patch("/api/terms/{term_id}")
    def edit_term(term_id: int, body: TermIn):
        term = body.term.strip()
        if not term:
            raise HTTPException(422, "Term cannot be blank.")
        with closing(open_db()) as db, db:
            updated = db.execute(
                "update term set origin=coalesce(origin,lower(term)), term=?,weight=?,source='user' where id=?",
                (term, body.weight, term_id),
            )
            if not updated.rowcount:
                raise HTTPException(404, "no such term")
        rt.reload()  # the engine sees the edited term at once (docs/bugs.md #43)
        return {"id": term_id, "term": term, "weight": body.weight}

    @app.patch("/api/tasks/{task_id}")
    def edit_task(task_id: int, body: TaskIn):
        with closing(open_db()) as db, db:
            updated = db.execute(
                "update task set status=?,marked_by='user',done_at=case when ?='done' "
                "then coalesce(done_at,unixepoch('subsec')) else null end where id=?", (body.status, body.status, task_id)
            )
            if not updated.rowcount:
                raise HTTPException(404, "no such task")
        return {"id": task_id, "status": body.status}

    @app.get("/api/subjects/{sid}/markup")
    def subject_data(sid: int):
        row = rt.db.execute("select id,name,vibe,plan_text,vibe_text,vibe_source from subject where id=?",
                            (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "no such subject")
        questions = rt.db.execute("select id,question,answer from subject_question where subject_id=? order by id", (sid,))
        return {**dict(row), "vibe": row["vibe"] or "", "plan_text": row["plan_text"] or "",
                "questions": [dict(question) for question in questions]}

    def embed_subject_vibes():
        """The vibe's vector at once; with the embedding server down the next refresh makes it."""
        from most.library.vibe import embed_vibes

        try:
            with index_lock, closing(open_db()) as db:
                embed_vibes(db, rt.embedder, rt.index)
        except ModelError:
            pass

    @app.patch("/api/subjects/{sid}/markup")
    def edit_subject(sid: int, body: SubjectIn):
        subject_data(sid)
        with closing(open_db()) as db, db:
            db.execute("update subject set vibe=coalesce(?,vibe),plan_text=coalesce(?,plan_text) where id=?",
                       (body.vibe, body.plan_text, sid))
        if body.vibe_text is not None:  # the person's description: the model never overwrites it
            from most.library.vibe import set_vibe_text

            with closing(open_db()) as db:
                set_vibe_text(db, sid, body.vibe_text)
            embed_subject_vibes()
        return subject_data(sid)

    @app.post("/api/subjects/{sid}/vibe")
    def describe_subject(sid: int):
        """The model describes how the subject is studied from its materials (asked for: over the person's text)."""
        from most.library.vibe import generate_vibe, vibe_role

        subject_data(sid)
        require_setup()
        role = vibe_role(rt.cfg.profile.roles)
        if not getattr(setup, "serves", lambda r: True)(role):
            model = rt.cfg.profile.roles[role].model if role in rt.cfg.profile.roles else role
            raise HTTPException(503, f"The vibe's model {model} is not running: start its server first.")
        try:
            with closing(open_db()) as db:
                generate_vibe(db, setup, sid, force=True, role=role)
        except (MarkupError, ModelError):
            raise HTTPException(502, "Describing the subject failed.") from None
        embed_subject_vibes()
        return subject_data(sid)

    @app.get("/api/subjects/similarity")
    def subjects_similarity():
        """How close every two subjects are: by vibe, by topic and both (vibe_weight from config.toml, [library])."""
        from most.library.vibe import subject_similarity

        return subject_similarity(rt.db, rt.index, rt.cfg.library.vibe_weight)

    @app.post("/api/subjects/{sid}/markup")
    def generate_subject(sid: int):
        subject = subject_data(sid)
        require_setup()
        if not (subject["plan_text"] or "").strip():
            raise HTTPException(422, "Enter a study plan first.")
        try:
            with closing(open_db()) as db:
                markup.subject(db, sid, subject["name"], subject["plan_text"])
        except (MarkupError, ModelError):
            raise HTTPException(502, "Subject markup failed.") from None
        return subject_data(sid)

    @app.patch("/api/markup/questions/{question_id}")
    def answer_question(question_id: int, body: AnswerIn):
        answer = body.answer.strip()
        if not answer:
            raise HTTPException(422, "Answer cannot be blank.")
        with closing(open_db()) as db, db:
            if not db.execute("update subject_question set answer=?,status='answered' where id=?",
                              (answer, question_id)).rowcount:
                raise HTTPException(404, "no such question")
        return {"id": question_id, "answer": answer}

    @app.get("/api/search")
    def search(q: str = "", subject: str | None = None, k: int = 12):
        db = rt.db
        mats = None
        if subject:
            mats = {r[0] for r in db.execute(
                "select m.id from material m join subject s on s.id = m.subject_id where s.name = ?", (subject,))}
        return {"query": q, "hits": library_hits(q, mats, max(1, min(k, 50)))}

    def library_hits(q, mats, k, *, minimum=None):
        from most.library.search import search_chunks, snippet
        snap, db = rt.snapshot, rt.db
        try:
            hits = search_chunks(q, snap, rt.embedder, k=k, material_ids=mats)
        except ModelError as e:  # the model server is down or answers nonsense: say so in words, do not crash
            hint = rt.cfg.profile.roles["embed"].start if "embed" in rt.cfg.profile.roles else ""
            raise HTTPException(503, "Search needs the embedding server, and it does not answer"
                                     + (f": start it with {hint}" if hint else "") + f" ({e}).") from e
        out = []
        for h in hits:
            if minimum is not None and h.score <= minimum:
                continue
            r = db.execute("select c.page, c.text, s.title as section, m.id as material_id, m.title as material, "
                           "sj.name as subject from chunk c join section s on s.id = c.section_id "
                           "join material m on m.id = s.material_id join subject sj on sj.id = m.subject_id "
                           "where c.id = ?", (h.chunk_id,)).fetchone()
            if r:
                out.append({"chunk_id": h.chunk_id, "score": round(h.score, 6), "page": r["page"],
                            "section": r["section"], "material_id": r["material_id"], "material": r["material"],
                            "subject": r["subject"], "snippet": snippet(r["text"], q)})
        return out

    @app.get("/api/tasks/{task_id}/theory")
    def task_theory(task_id: int):
        from most.library.task_theory import task_query

        db = rt.db
        task = db.execute(
            "select t.*,m.path,m.kind,m.subject_id from task t join material m on m.id=t.material_id where t.id=?",
            (task_id,),
        ).fetchone()
        if not task:
            raise HTTPException(404, "no such task")
        if not local_index:
            raise HTTPException(503, "Related theory requires a local embedding profile.")
        candidates = {row[0] for row in db.execute(
            "select id from material where subject_id=? and id!=? and homework=0 and status='ready'",
            (task["subject_id"], task["material_id"]),
        )}
        query = task_query(db, task) if candidates else ""
        return {"hits": library_hits(query, candidates, 3, minimum=0) if query else []}

    @app.get("/api/chunks/{cid}")
    def chunk(cid: int):
        r = rt.db.execute("select c.id, c.page, c.text, s.material_id, s.id as section_id, s.title from chunk c "
                          "join section s on s.id = c.section_id where c.id = ?", (cid,)).fetchone()
        if not r:
            raise HTTPException(404, "no such chunk")
        return dict(r)

    # ---------- engine ----------
    @app.get("/api/state/active")
    def get_active():
        return {"ids": sorted(rt.picked())}

    @app.put("/api/state/active")
    def put_active(body: ActiveIn):
        rt.set_picked(frozenset(body.ids))
        return {"ids": sorted(body.ids)}

    @app.put("/api/reading")
    def put_reading(body: ReadingIn):
        """The reader shows a page (A4): the last place and the visit go to progress/reading."""
        from most.library.progress import record_page

        with closing(open_db()) as db:
            try:
                return {"section_id": record_page(db, body.material_id, body.page)}
            except LookupError:
                raise HTTPException(404, "no such material") from None
            except ValueError as e:  # a page the book does not have (docs/bugs.md #55)
                raise HTTPException(422, str(e)) from None

    @app.get("/api/state")
    def get_state():
        s = rt.state()
        return {"current": s.current, "picked": sorted(s.picked), "recent": sorted(s.recent),
                "todo_task_sections": sorted(s.todo_task_sections)}

    @app.get("/api/params")
    def get_params():
        return dataclasses.asdict(rt.engine.params)

    @app.put("/api/params")
    def put_params(body: dict):
        rt.set_params(_params_from(rt.engine.params, body))
        return dataclasses.asdict(rt.engine.params)

    @app.post("/api/probe")
    def probe(body: ProbeIn):
        params = _params_from(rt.engine.params, body.params)
        eng = rt.engine if params == rt.engine.params else Engine(rt.snapshot, rt.embedder, make_recommender(rt.cfg.recommender, rt.snapshot), params)
        picked = frozenset(body.active) if body.active is not None else rt.picked()
        d = eng.evaluate(Post(body.text, topic=body.topic, formulas=tuple(body.formulas)), rt.state(picked))
        return probe_answer(d)

    def probe_answer(d):
        section = None
        if d.section_id is not None:
            r = rt.db.execute("select s.id, s.title, s.material_id, m.title as material from section s "
                              "join material m on m.id = s.material_id where s.id = ?", (d.section_id,)).fetchone()
            ch = rt.db.execute("select page, text from chunk where id = ?", (d.chunk_id,)).fetchone()
            if r is not None and ch is not None:
                section = {**dict(r), "page": ch["page"], "chunk_text": ch["text"]}
        return {"decision": decision_to_json(d), "section": section}

    @app.post("/api/comment")
    def comment_on(body: CommentIn):
        """1-2 sentences beside a shown hook, after the overlay is up; source "none" keeps the overlay's quote."""
        post = body.text.strip()
        if not post:
            raise HTTPException(422, "the post's text is empty")
        r = rt.db.execute("select s.title, s.summary, s.path, m.title as material from section s "
                          "join material m on m.id = s.material_id where s.id = ?", (body.section_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "no such section")
        ch = rt.db.execute("select text from chunk where id = ? and section_id = ?",
                           (body.chunk_id, body.section_id)).fetchone() if body.chunk_id is not None else None
        if ch is None:
            ch = rt.db.execute("select text from chunk where section_id = ? order by id limit 1",
                               (body.section_id,)).fetchone()
        path = " › ".join(x for x in (r["material"], r["path"], r["title"]) if x)  # path: the parents
        out = commenter.comment(post, path, r["summary"] or "", ch["text"] if ch else "",
                                key=(body.section_id, body.chunk_id))
        return dataclasses.asdict(out)

    @app.post("/api/probe/cards")
    def probe_cards(body: FeedCardsIn):
        screen = rt.engine.evaluate_screen([Post(title) for title in body.titles], rt.state())
        return {"item": screen.item, **probe_answer(screen.decision)}

    @app.post("/api/probe/screen")
    async def probe_screen(request: Request, ocr_only: bool = False):
        """A screenshot as the raw body (not a multipart upload: that spools big files to disk): the posts on it
        (VLM, or OCR as the fallback), each item's decision and the screen's. The picture stays in memory."""
        body = await request.body()
        return await run_in_threadpool(_probe_screen, body, ocr_only)

    def _probe_screen(body: bytes, ocr_only: bool) -> dict:
        import io

        from PIL import Image, UnidentifiedImageError

        from most.engine.pipeline import decision_to_json as as_json
        from most.screen.analyze import analyze_frame
        if not body:
            raise HTTPException(422, "send the screenshot as the request body")
        if len(body) > MAX_SCREEN_BYTES:
            raise HTTPException(413, "screenshot is too big")
        try:
            with Image.open(io.BytesIO(body)) as img:
                if img.size[0] * img.size[1] > MAX_SCREEN_PIXELS:  # checked before decoding (docs/bugs.md #39)
                    raise HTTPException(413, f"picture of {img.size[0]}x{img.size[1]} is too big for a screenshot")
                frame = img.convert("RGB")
        except Image.DecompressionBombError as e:
            raise HTTPException(413, f"picture is too big: {e}") from e
        except (UnidentifiedImageError, OSError) as e:
            raise HTTPException(422, f"not a picture: {e}") from e
        vlm = None if ocr_only else app.state.screen_vlm
        ocr = app.state.screen_ocr
        r = analyze_frame(frame, rt.engine, rt.state(), vlm=vlm, ocr=ocr)
        error = r.error
        if vlm is None and ocr is None:
            error = "no VLM in this profile and no Windows OCR on this machine"
        items = []
        for i, item in enumerate(r.items):
            d = r.screen.items[i] if r.screen else None
            items.append({"topic": item.topic, "text_seen": item.text_seen, "formulas": list(item.formulas),
                          "kind": item.kind, "is_educational": item.is_educational,
                          "box": dataclasses.asdict(item.box) if item.box else None,
                          "decision": as_json(d) if d else None})
        decision = r.screen.decision if r.screen else None
        section = None
        if decision is not None and decision.section_id is not None:
            row = rt.db.execute("select s.id, s.title, s.material_id, m.title as material from section s "
                                "join material m on m.id = s.material_id where s.id = ?", (decision.section_id,)).fetchone()
            ch = rt.db.execute("select page, text from chunk where id = ?", (decision.chunk_id,)).fetchone()
            section = {**dict(row), "page": ch["page"] if ch else None, "chunk_text": ch["text"] if ch else ""}
        return {"source": r.source, "error": error, "width": frame.size[0], "height": frame.size[1],
                "timings": {k: round(v, 4) for k, v in r.timings.items()}, "items": items,
                "item": r.screen.item if r.screen else None,
                "decision": as_json(decision) if decision else None, "section": section}

    if HUB_DIST.exists():
        app.mount("/", HubFiles(directory=HUB_DIST, html=True), name="hub")
    return app


MAX_SCREEN_BYTES = 30 * 1024 * 1024
MAX_SCREEN_PIXELS = 7680 * 4320  # an 8K screen; a bigger «screenshot» is refused before it is decoded


def _screen_vlm(rt):
    """describe_screen on the profile's vlm role, or None (no role, or the fake profile)."""
    prof = rt.cfg.profile
    if "vlm" not in prof.roles or prof.base_url.startswith("fake://"):
        return None
    from most.screen.vlm import describe_screen
    client = ModelClient(prof)
    return lambda data, w, h: describe_screen(client, data, w, h)


def _screen_ocr():
    import sys
    if sys.platform != "win32":
        return None
    try:
        import winocr  # noqa: F401
    except ImportError:
        return None
    from most.screen.ocr import read_lines
    return read_lines
