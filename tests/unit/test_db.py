from most.store.db import open_db

TABLES = {"subject", "material", "section", "chunk", "term", "edge_sim", "progress",
          "task", "reading", "event", "setting", "job"}


def tables(con):
    return {r[0] for r in con.execute("select name from sqlite_master where type='table'")}


def test_fresh_db_has_all_tables(tmp_path):
    con = open_db(tmp_path / "most.db")
    assert TABLES <= tables(con)


def test_reopen_keeps_data_and_schema(tmp_path):
    p = tmp_path / "most.db"
    con = open_db(p)
    con.execute("insert into subject(name) values ('Crypto')")
    con.commit()
    con.close()
    con2 = open_db(p)
    assert [tuple(r) for r in con2.execute("select name from subject")] == [("Crypto",)]
    assert TABLES <= tables(con2)


def test_deleting_material_cascades_to_sections_and_chunks(tmp_path):
    con = open_db(tmp_path / "most.db")
    con.execute("insert into subject(id, name) values (1, 'S')")
    con.execute("insert into material(id, subject_id, kind, path, title) values (1, 1, 'pdf', 'a.pdf', 'A')")
    con.execute("insert into section(id, material_id, title, page_from, page_to, ord, source) values (1, 1, 'Intro', 1, 2, 0, 'toc')")
    con.execute("insert into chunk(id, section_id, page, text, tokens) values (1, 1, 1, 'x', 1)")
    con.execute("insert into term(section_id, term, weight) values (1, 'rsa', 0.9)")
    con.commit()
    con.execute("delete from material where id = 1")
    con.commit()
    for t in ("section", "chunk", "term"):
        assert con.execute(f"select count(*) from {t}").fetchone()[0] == 0


def test_rows_are_accessible_by_name(tmp_path):
    con = open_db(tmp_path / "most.db")
    con.execute("insert into subject(name) values ('Crypto')")
    row = con.execute("select * from subject").fetchone()
    assert row["name"] == "Crypto"
