"""The library list reads the database a fixed number of times, however many books (code review: 29 SELECTs
for 3 subjects and 12 books, two per book); the answer keeps its order, counts and empty subjects."""
from tests.unit import pdf_factory as pf
from tests.unit.test_api import client, upload  # noqa: F401 - the fixture


def selects(client):
    """The handler, called here: its connection is this thread's (rt.db is per thread), so the trace sees it."""
    route = next(r for r in client.app.routes if getattr(r, "path", "") == "/api/library" and "GET" in r.methods)
    seen = []
    client.rt.db.set_trace_callback(lambda sql: seen.append(sql) if sql.lstrip().lower().startswith("select") else None)
    try:
        body = route.endpoint()
    finally:
        client.rt.db.set_trace_callback(None)
    return body, len(seen)


def test_the_list_costs_the_same_for_two_books_and_for_six(client, tmp_path):  # noqa: F811
    upload(client, pf.with_toc(tmp_path / "a.pdf"), subject="Crypto")
    upload(client, pf.with_headings(tmp_path / "b.pdf"), subject="Signals")
    _, two = selects(client)
    for i, subject in enumerate(("Crypto", "Signals", "Algebra", "Algebra")):
        upload(client, pf.with_toc(tmp_path / f"c{i}.pdf", chapters=((f"Chapter {i}", 2), (f"More {i}", 1))),
               subject=subject)
    with client.rt.db:
        client.rt.db.execute("insert into subject(name) values ('Empty')")
    body, six = selects(client)
    assert two == six <= 5

    names = [s["name"] for s in body["subjects"]]
    assert names == sorted(names) and "Empty" in names and next(s for s in body["subjects"]
                                                                if s["name"] == "Empty")["materials"] == []
    algebra = next(s for s in body["subjects"] if s["name"] == "Algebra")["materials"]
    assert [m["id"] for m in algebra] == sorted(m["id"] for m in algebra) and len(algebra) == 2
    for subject in body["subjects"]:
        for m in subject["materials"]:
            got = [(x["id"], x["chunks"]) for x in m["sections"]]
            want = client.rt.db.execute(
                "select s.id, (select count(*) from chunk c where c.section_id = s.id) from section s "
                "where s.material_id = ? order by s.ord", (m["id"],)).fetchall()
            assert got == [tuple(r) for r in want] and m["file"].endswith(".pdf")
