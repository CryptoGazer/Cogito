"""Timur's requirement (2026-12-11): open chapters stay in play - a far one weighs as much as the current one - and
chapters are closed one by one, in any order, only by the person: no cascade, nothing closes a chapter by itself,
and a done chapter is never offered. Checked against the library's own paths: reading, recutting, importing."""
from fastapi.testclient import TestClient

from most.engine.progress import ProgressState
from most.library.bundle import export_library, import_library
from most.library.ingest import ingest_pdf, rechunk_material, refresh_library
from most.library.progress import record_page
from tests.unit import pdf_factory as pf
from tests.unit.test_api import client, upload  # noqa: F401 - the fixture
from tests.unit.test_bundle import Lib

CHAPTERS = (("Intro", 2), ("RSA", 2), ("Elliptic Curves", 2), ("Hashing", 2), ("Diffie-Hellman", 2))


def statuses(db, mid):
    return [s for (s,) in db.execute("select status from section where material_id = ? order by ord", (mid,))]


def test_chapters_close_one_by_one_in_any_order_and_open_again(client, tmp_path):  # noqa: F811
    job = upload(client, pf.with_toc(tmp_path / "c.pdf", chapters=CHAPTERS))
    ids = [s["id"] for s in client.get("/api/library").json()["subjects"][0]["materials"][0]["sections"]]
    for k in (4, 1):  # the last chapter first, then the second: no order
        assert client.patch(f"/api/sections/{ids[k]}/status", json={"status": "done"}).status_code == 200
    db = client.rt.db
    assert statuses(db, job["material_id"]) == ["open", "done", "open", "open", "done"]  # no cascade either way
    client.patch(f"/api/sections/{ids[4]}/status", json={"status": "open"})
    assert statuses(db, job["material_id"]) == ["open", "done", "open", "open", "open"]


def test_reading_and_recutting_close_nothing(tmp_path):
    lib = Lib(tmp_path / "lib")
    mid = ingest_pdf(pf.with_toc(tmp_path / "c.pdf", chapters=CHAPTERS), "Crypto", lib.db, lib.emb, lib.idx)
    lib.db.execute("update section set status = 'done' where title = 'Elliptic Curves'")
    lib.db.commit()
    for page in range(1, 11):  # the whole book read, chapter after chapter
        record_page(lib.db, mid, page, now=1000.0 + 60 * page)
    rechunk_material(lib.db, mid)
    assert statuses(lib.db, mid) == ["open", "open", "done", "open", "open"]


def test_a_far_open_chapter_is_offered_and_a_done_one_never(tmp_path):
    lib = Lib(tmp_path / "lib")
    ingest_pdf(pf.with_toc(tmp_path / "c.pdf", chapters=CHAPTERS), "Crypto", lib.db, lib.emb, lib.idx)
    post = ("Diffie-Hellman. Public key cryptography uses a pair of keys. "  # words of the test corpus: the fake
            "The modulus is the product of two primes.")                     # embedder knows no meaning
    from most.config import EngineParams
    from most.engine.pipeline import Engine
    from most.engine.recommend.base import ThresholdRecommender
    from most.engine.snapshot import load_snapshot
    from most.engine.types import Post

    def top(current):
        snap = load_snapshot(lib.db, lib.idx)
        d = Engine(snap, lib.emb, ThresholdRecommender(), EngineParams()).evaluate(
            Post(post), ProgressState(current=lib.sid(current)))
        return [t.title for t in d.trace.top]

    assert top("Intro")[0] == "Diffie-Hellman"  # four chapters ahead of where the person reads, not discounted
    lib.db.execute("update section set status = 'done' where title = 'Diffie-Hellman'")
    lib.db.commit()
    assert "Diffie-Hellman" not in top("Intro")


def test_an_import_from_the_4090_keeps_the_chapters_closed_here(tmp_path):
    big = Lib(tmp_path / "gpu")  # the 4090 marks the book up; nobody closes chapters there
    pdf = pf.with_toc(tmp_path / "c.pdf", chapters=CHAPTERS)
    ingest_pdf(pdf, "Crypto", big.db, big.emb, big.idx)
    assert refresh_library(big.db, big.emb, big.idx)
    first = tmp_path / "first.zip"
    export_library(big.db, big.root, first)

    mac = Lib(tmp_path / "mac")
    import_library(mac.db, mac.root, first, mac.emb, mac.idx)
    mac.db.execute("update section set status = 'done' where title in ('Hashing', 'RSA')")  # out of order
    mac.db.commit()

    big.db.execute("update section set summary = 'A newer markup.' where title = 'Intro'")  # marked up again there
    big.db.commit()
    second = tmp_path / "second.zip"
    export_library(big.db, big.root, second)
    import_library(mac.db, mac.root, second, mac.emb, mac.idx)

    mid = mac.db.execute("select id from material").fetchone()[0]
    assert statuses(mac.db, mid) == ["open", "done", "open", "done", "open"]
    assert mac.one("select summary from section where title = 'Intro'") == ("A newer markup.",)
