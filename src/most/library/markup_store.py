"""SQLite writes and read models for Library markup."""

import json
from collections import Counter

from most.library.markup import PROMPT_VERSION


def save_section(db, sid, markup, model, overview_max_words=1000):
    """Write inside the worker's transaction, together with the job result. The model's overview mark (#72) holds
    only for a section of at most `overview_max_words` words ([library] in config.toml): a long chapter is never one."""
    overview = markup.overview and overview_max_words > 0 and section_words(db, sid) <= overview_max_words
    db.execute(
        "update section set summary=?, markup='done', markup_model_id=?, markup_prompt_version=?, "
        "markup_updated_at=unixepoch('subsec'), markup_error=null, overview=? where id=?",
        (markup.summary, model, PROMPT_VERSION, int(overview), sid),
    )
    existing = db.execute("select term, origin, source from term where section_id=? and source!='model'", (sid,))
    reserved = set()
    for term, origin, source in existing:
        reserved.add(term.lower())
        if source == "user":
            reserved.add(origin or term.lower())
    db.execute("delete from term where section_id=? and source='model'", (sid,))
    db.executemany("insert into term(section_id,term,weight,source,origin) values(?,?,1,'model',?)",
                   [(sid, term, term.lower()) for term in markup.terms if term.lower() not in reserved])
    db.execute("delete from section_topic where section_id=?", (sid,))
    db.executemany("insert or ignore into section_topic values (?,?)", [(sid, topic) for topic in markup.topics])
    db.execute("delete from section_skill where section_id=?", (sid,))
    for skill in markup.skills:
        db.execute("insert or ignore into skill(name) values (?)", (skill.name,))
        db.execute("insert or ignore into section_skill(section_id,skill_id) select ?,id from skill where name=?",
                   (sid, skill.name))
    db.execute("delete from edge_sim where a=? and kind in ('prereq','same_method')", (sid,))
    neighbors = {}
    rows = db.execute("select title,id from section where material_id=(select material_id from section where id=?)", (sid,))
    for title, target in rows:
        neighbors.setdefault(title, []).append(target)
    for kind, titles in (("prereq", markup.prereq_titles), ("same_method", markup.same_method_titles)):
        for title in set(titles):
            targets = neighbors.get(title, [])
            if len(targets) == 1 and targets[0] != sid:
                db.execute("insert into edge_sim values (?,?,?,1)", (sid, targets[0], kind))


def section_words(db, sid) -> int:
    return sum(len(text.split()) for (text,) in db.execute("select text from chunk where section_id=?", (sid,)))


def clear_section(db, sid):
    """The user marked the section as service: the model's markup no longer applies. User terms stay."""
    db.execute("update section set summary='', markup='none', markup_model_id=null, markup_prompt_version=null, "
               "markup_updated_at=null, markup_error=null, overview=0 where id=?", (sid,))
    db.execute("delete from term where section_id=? and source='model'", (sid,))
    db.execute("delete from section_topic where section_id=?", (sid,))
    db.execute("delete from section_skill where section_id=?", (sid,))
    db.execute("delete from edge_sim where (a=? or b=?) and kind in ('prereq','same_method')", (sid, sid))


def save_tasks(db, material, tasks):
    """Upsert the tasks found now. A task found earlier and not now goes, unless the person touched it (marked_by
    'user'): a better reading (a continuation page is no new task, 2026-12-11) must not leave stale duplicates."""
    counts = Counter()
    found: set[str] = set()
    legacy = {}
    for row in db.execute("select id,page,label from task where material_id=? and import_key is null order by id", (material,)):
        legacy.setdefault((row["page"], " ".join(row["label"].lower().split())), []).append(row["id"])
    for task in tasks:
        key = (task.page, " ".join(task.label.lower().split()))
        counts[key] += 1
        import_key = json.dumps((*key, counts[key]))
        found.add(import_key)
        bbox = json.dumps(task.bbox) if task.bbox is not None else None
        old_ids = legacy.get(key, [])
        if old_ids and not db.execute("select 1 from task where material_id=? and import_key=?", (material, import_key)).fetchone():
            db.execute("update task set import_key=? where id=?", (import_key, old_ids.pop(0)))
        db.execute(
            "insert into task(material_id,section_id,label,page,bbox,marked_by,import_key) values(?,?,?,?,?,'auto',?) "
            "on conflict(material_id,import_key) where import_key is not null "
            "do update set bbox=excluded.bbox, section_id=excluded.section_id",
            (material, task.section_id, task.label, task.page, bbox, import_key),
        )
    stale = [r[0] for r in db.execute("select id, import_key from task where material_id=? and marked_by='auto' "
                                      "and import_key is not null", (material,)) if r[1] not in found]
    db.executemany("delete from task where id=?", [(i,) for i in stale])


def section_data(db, section):
    sid = section["id"]
    latest = db.execute(
        "select state,error from markup_job_section where section_id=? order by job_id desc limit 1", (sid,)
    ).fetchone()
    state = {"queued": "working", "working": "working", "error": "error"}.get(latest["state"] if latest else "")
    terms = [dict(t) for t in db.execute(
        "select id,term,weight,source from term t where section_id=? and "
        "(source='user' or not exists (select 1 from term u where u.section_id=t.section_id and u.source='user' "
        "and u.origin=coalesce(t.origin,lower(t.term)))) order by weight desc,id", (sid,)
    )]
    return {
        "state": state or ("done" if section["markup"] == "done" else "basic"),
        "error": latest["error"] if latest and state == "error" else None,
        "summary": section["summary"] or None,
        "topics": [row[0] for row in db.execute("select topic from section_topic where section_id=? order by topic", (sid,))],
        "skills": [row[0] for row in db.execute(
            "select name from section_skill join skill on skill.id=skill_id where section_id=? order by name", (sid,))],
        "prereqTitles": _relations(db, sid, "prereq"),
        "sameMethodTitles": _relations(db, sid, "same_method"),
        "terms": terms,
        # a homework section's tasks, each with the course chapter it practises (task_link rank 1)
        "tasks": [dict(row) for row in db.execute(
            "select t.id,t.label,t.page,t.status,s.id as chapterId,s.title as chapter,s.material_id as chapterMaterial,"
            "s.page_from as chapterPage,l.score from task t left join task_link l on l.task_id=t.id and l.rank=1 "
            "left join section s on s.id=l.section_id where t.section_id=? order by t.page,t.id", (sid,))],
        # a course chapter's homework: the tasks whose nearest chapter it is
        "homework": [dict(row) for row in db.execute(
            "select t.id,t.label,t.page,t.status,t.material_id as material,m.title as sheet,l.score from task_link l "
            "join task t on t.id=l.task_id join material m on m.id=t.material_id where l.section_id=? and l.rank=1 "
            "order by m.title,t.page,t.id", (sid,))],
    }


def _relations(db, sid, kind):
    return [row[0] for row in db.execute(
        "select title from edge_sim join section on section.id=b where a=? and edge_sim.kind=? order by section.ord", (sid, kind)
    )]
