"""Persistent Library jobs. Network calls run outside SQLite write transactions."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pymupdf

from most.library.homework import extract_tasks, read_homework_pages
from most.library.ingest import refresh_library
from most.library.layout import read_layout, section_at, section_bounds
from most.library.markup import markup_section, markup_subject, prompt_bytes
from most.library.markup_jobs import run_markup_job
from most.library.markup_priority import markup_order
from most.library.markup_preview import build_section_context
from most.library.markup_store import save_section, save_tasks
from most.library.progress import progress_state
from most.store.db import open_db

log = logging.getLogger(__name__)


def _owner(sections, bounds, task):
    # The bottom of the task's line: a section starts at its heading's baseline, which lies below the middle of a
    # heading in large type — a task heading that is the section's own heading belongs to that section.
    y = task.bbox[3] if task.bbox else None
    k = section_at(bounds, task.page, y)
    return sections[k][0] if k is not None else None


def collect_tasks(db, material, setup=None):
    row = db.execute("select path,homework,kind from material where id=?", (material,)).fetchone()
    if row["kind"] != "pdf":  # tasks are found on PDF pages; text materials have none yet
        return
    sections = db.execute("select id,title,page_from from section where material_id=? order by ord,id",
                          (material,)).fetchall()
    with pymupdf.open(row["path"]) as doc:
        bounds = section_bounds(read_layout(doc), [(title, first) for _sid, title, first in sections])
        pages = read_homework_pages(doc)
    tasks = extract_tasks(pages, client=setup if row["homework"] else None)
    # The task's own place decides its section, by the bounds its chunks are cut by: a task above a
    # heading on a shared page belongs to the section that ends there.
    tasks = tuple(replace(t, section_id=_owner(sections, bounds, t)) for t in tasks)
    with db:
        save_tasks(db, material, tasks)


def job_data(db, job_id):
    row = db.execute("select target_id,step,error from job where id=? and kind='markup'", (job_id,)).fetchone()
    if row is None:
        return None
    sections = [dict(s) for s in db.execute(
        "select section_id,state,attempts,error from markup_job_section where job_id=? order by section_id", (job_id,)
    )]
    return {"id": job_id, "material_id": row["target_id"], "state": row["step"], "error": row["error"],
            "done": sum(s["state"] == "done" for s in sections), "failed": sum(s["state"] == "error" for s in sections),
            "total": len(sections), "sections": sections}


class LibraryMarkup:
    def __init__(self, runtime, setup, index_lock, *, local_index):
        self.runtime = runtime
        self.setup = setup
        self.index_lock = index_lock
        self.local_index = local_index
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="library-markup")

    def start(self):
        if self.setup is not None:
            with closing(open_db(self.runtime.db_path)) as db, db:
                db.execute("update markup_job_section set state='queued' where state='working'")
                db.execute("update job set step='queued' where kind='markup' and step='working'")
                pending = db.execute("select id from job where kind='markup' and step='queued' order by id").fetchall()
            for (job_id,) in pending:
                self.pool.submit(self._run, job_id)
        if self.local_index and self.runtime.index.exists("chunk_ids"):
            self.pool.submit(self.refresh)

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def enqueue(self, material, *, force=False, failed_job=None):
        with closing(open_db(self.runtime.db_path)) as db, db:
            db.execute("begin immediate")
            active = db.execute("select id from job where kind='markup' and target_id=? and step in ('queued','working')",
                                (material,)).fetchone()
            if active:
                return active[0]
            if failed_job is not None:
                rows = db.execute("select section_id from markup_job_section where job_id=? and state='error'",
                                  (failed_job,)).fetchall()
            else:
                # Only sections with text: service sections (Index, Contents...) have no chunks to mark up.
                rows = db.execute("select id from section where material_id=? and (? or markup!='done') "
                                  "and exists (select 1 from chunk where chunk.section_id = section.id) order by ord,id",
                                  (material, force)).fetchall()
            job_id = db.execute("insert into job(kind,target_id,step,total) values('markup',?,?,?)",
                                (material, "queued" if rows else "done", len(rows))).lastrowid
            db.executemany("insert into markup_job_section(job_id,section_id) values (?,?)",
                           [(job_id, sid) for (sid,) in rows])
        if rows:
            self.pool.submit(self._run, job_id)
        return job_id

    def refresh(self):
        if not self.local_index or not self.runtime.index.exists("chunk_ids"):
            return False
        with self.index_lock, closing(open_db(self.runtime.db_path)) as db:
            refreshed = refresh_library(db, self.runtime.embedder, self.runtime.index)
            if refreshed:
                self.runtime.reload()
            return refreshed

    def _run(self, job_id):
        with closing(open_db(self.runtime.db_path)) as db:
            try:
                self._process(db, job_id)
            except Exception:
                log.exception("Library markup job %s failed", job_id)
                with db:
                    db.execute("update markup_job_section set state='error',error='Markup job failed.' "
                               "where job_id=? and state in ('queued','working')", (job_id,))
                    db.execute("update job set step='done',error='Markup job failed.' where id=? and step!='cancelled'", (job_id,))

    def _process(self, db, job_id):
        with db:
            claimed = db.execute("update job set step='working' where id=? and step='queued'", (job_id,)).rowcount
        if not claimed:
            return
        material = db.execute("select target_id from job where id=?", (job_id,)).fetchone()[0]
        pending = [row[0] for row in db.execute(
            "select section_id from markup_job_section join section on section.id=section_id "
            "where job_id=? and state='queued' order by section.ord, section.id", (job_id,)
        )]
        profile = self.runtime.cfg.profile.roles.get("setup")
        model = profile.model if profile else "test-setup"
        workers = profile.parallel if profile else 1
        library = getattr(self.runtime.cfg, "library", None)  # [library]: how long an overview may be (#72)
        overview_words = library.overview_max_words if library is not None else 1000
        lock = threading.RLock()  # several sections may be in flight (parallel); one writer at a time

        def process(sid):
            with lock:
                context = build_section_context(db, sid, prompt_bytes(self.setup))
            markup = markup_section(self.setup, context)  # the model call runs outside the lock
            with lock, db:
                recorded = db.execute(
                    "update markup_job_section set state='done',error=null "
                    "where job_id=? and section_id=? and state='working'", (job_id, sid)
                ).rowcount
                if recorded:
                    save_section(db, sid, markup, model, overview_words)

        def working():
            with lock:
                return db.execute("select step from job where id=?", (job_id,)).fetchone()[0] == "working"

        def report(update):
            key = (job_id, update.section_id)
            with lock, db:
                db.execute("begin immediate")
                if not working():
                    return
                if update.state == "working":
                    db.execute("update markup_job_section set state='working',attempts=attempts+1 where job_id=? and section_id=?", key)
                elif update.state == "error":
                    db.execute("update markup_job_section set state='error',error=? where job_id=? and section_id=?",
                               (update.error, *key))
                    db.execute("update section set markup_error=? where id=?", (update.error, update.section_id))
                db.execute("update job set done=(select count(*) from markup_job_section where job_id=? and state='done') "
                           "where id=?", (job_id, job_id))

        def prioritize(remaining):
            # The person may move on while the book is marked up: ask what they need now before each section.
            with lock:
                return markup_order(db, remaining, progress_state(db, self.runtime.picked()))

        run_markup_job(pending, active_section_ids=self.runtime.picked(), process=process, report=report,
                       should_continue=working, prioritize=prioritize, workers=workers)
        try:
            if working() and db.execute("select homework from material where id=?", (material,)).fetchone()[0]:
                collect_tasks(db, material, self.setup)
        except Exception:
            log.exception("Task extraction failed for Library material %s", material)
            with db:
                db.execute("update job set error='Task extraction failed.' where id=?", (job_id,))
        try:  # the subject got new markup: the model describes how it is studied (never over the person's text)
            if working():
                from most.library.vibe import generate_vibe, vibe_role

                subject = db.execute("select subject_id from material where id=?", (material,)).fetchone()[0]
                role = vibe_role(self.runtime.cfg.profile.roles)
                # once; only when the vibe's model is the one loaded (else `most vibe` after swapping the servers)
                served = getattr(self.setup, "serves", lambda r: True)(role)
                if served and not db.execute("select vibe_text from subject where id=?", (subject,)).fetchone()[0]:
                    generate_vibe(db, self.setup, subject, role=role)
        except Exception:
            log.exception("Describing the subject of Library material %s failed", material)
        with db:
            db.execute("update job set step='done' where id=? and step='working'", (job_id,))
        self.refresh()

    def subject(self, db, subject_id, name, plan):
        result = markup_subject(self.setup, name, plan)
        with db:
            db.execute("update subject set vibe=? where id=? and vibe=''", (result.vibe, subject_id))
            db.execute("delete from subject_question where subject_id=? and answer is null", (subject_id,))
            db.executemany("insert or ignore into subject_question(subject_id,question) values(?,?)",
                           [(subject_id, question) for question in result.clarifying_questions])
