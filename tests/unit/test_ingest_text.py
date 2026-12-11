"""Not only PDF (TASKS item 3): Markdown and text files, a folder of code and homework — fragments per
file and per function. A "page" of a text material is a line number."""
import textwrap

import pytest

from most.library.ingest import IngestError, ingest_folder, ingest_path, ingest_text
from most.library.textfiles import split_file
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf

MD = textwrap.dedent("""\
    Notes for the exam, read before the lecture.

    # Public Key Cryptography
    Public key systems use a key pair: anyone encrypts with the public key, only the owner decrypts.

    ## RSA
    RSA multiplies two large primes; the modulus is public and the factors stay secret.
    Encryption raises the message to the public exponent modulo n.

    ## Diffie-Hellman
    Two parties agree on a shared secret over an open channel using modular exponentiation.

    # References
    Rivest, Shamir, Adleman 1978.
    """)

PY = textwrap.dedent('''\
    """Toy RSA helpers."""
    import math

    E = 65537


    def modulus(p, q):
        """The public modulus is the product of two primes."""
        return p * q


    class KeyPair:
        """Holds the public exponent and the modulus."""

        def __init__(self, p, q):
            self.n = modulus(p, q)

        def encrypt(self, m):
            return pow(m, E, self.n)


    if __name__ == "__main__":
        print(KeyPair(61, 53).encrypt(42))
        print("done")
        print(math.pi)
    ''')

TS = textwrap.dedent("""\
    import { api } from "./api";

    export function modulus(p: number, q: number) {
      return p * q;
    }

    export const encrypt = (m: number, e: number, n: number) => {
      return m ** e % n;
    };

    export class KeyPair {
      n = 0;
    }
    """)


@pytest.fixture
def env(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    return db, emb, VectorIndex(tmp_path, emb.model_id), tmp_path


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def sections(db, mid):
    return [tuple(r) for r in db.execute("select title, level, page_from, page_to, source from section "
                                         "where material_id = ? order by ord", (mid,))]


def test_markdown_sections_follow_headings_with_line_ranges(env):
    db, emb, idx, tmp = env
    mid = ingest_text(write(tmp / "crypto-notes.md", MD), "Crypto", db, emb, idx)
    assert sections(db, mid) == [("crypto-notes", 1, 1, 2, "text"),
                                 ("Public Key Cryptography", 1, 3, 5, "headings"),
                                 ("RSA", 2, 6, 9, "headings"),
                                 ("Diffie-Hellman", 2, 10, 12, "headings"),
                                 ("References", 1, 13, 14, "headings")]
    m = db.execute("select kind, status from material where id = ?", (mid,)).fetchone()
    assert tuple(m) == ("markdown", "ready")
    rsa = db.execute("select page, text from chunk c join section s on s.id = c.section_id where s.title = 'RSA'").fetchall()
    assert rsa and rsa[0]["page"] == 6 and "modulus is public" in rsa[0]["text"]
    assert not db.execute("select count(*) from chunk c join section s on s.id = c.section_id "
                          "where s.title = 'References'").fetchone()[0]  # service rule as for PDF
    assert {"rsa", "diffie-hellman"} <= {r[0] for r in db.execute("select term from term where source = 'title'")}


def test_python_is_split_per_function_and_method(env):
    db, emb, idx, tmp = env
    mid = ingest_text(write(tmp / "code" / "rsa_tools.py", PY), "Crypto", db, emb, idx)
    got = sections(db, mid)
    assert ("modulus()", 1, 7, 9, "code") in got
    assert ("class KeyPair", 1, 12, 13, "code") in got  # trailing blank lines are not part of a section
    assert ("KeyPair.__init__()", 2, 15, 16, "code") in got
    assert ("KeyPair.encrypt()", 2, 18, 19, "code") in got
    assert any(t.startswith("rsa_tools.py") for t, *_ in got)  # module-level code: imports, constants, main
    assert db.execute("select kind from material where id = ?", (mid,)).fetchone()[0] == "code"
    text = db.execute("select text from chunk c join section s on s.id = c.section_id "
                      "where s.title = 'KeyPair.encrypt()'").fetchone()[0]
    assert "pow(m, E, self.n)" in text


def test_typescript_is_split_at_top_level_declarations():
    parts = split_file(TS, ".ts", "rsa.ts")
    titles = [p.title for p in parts]
    assert titles == ["rsa.ts", "modulus()", "encrypt()", "class KeyPair"] or titles == ["modulus()", "encrypt()", "class KeyPair"]
    m = next(p for p in parts if p.title == "modulus()")
    assert (m.line_from, m.line_to) == (3, 5)


def test_broken_python_falls_back_to_the_whole_file():
    parts = split_file("def broken(:\n    pass\n", ".py", "bad.py")
    assert [(p.title, p.line_from, p.line_to) for p in parts] == [("bad.py", 1, 2)]


def test_plain_text_is_one_section_and_the_same_file_twice_adds_nothing(env):
    db, emb, idx, tmp = env
    path = write(tmp / "lecture.txt", "Lecture three covers modular arithmetic and inverses.\n" * 30)
    a = ingest_text(path, "Crypto", db, emb, idx)
    b = ingest_text(path, "Crypto", db, emb, idx)
    assert a == b and sections(db, a) == [("lecture", 1, 1, 30, "text")]
    assert db.execute("select count(*) from material").fetchone()[0] == 1


def test_empty_or_binary_files_are_rejected(env):
    db, emb, idx, tmp = env
    with pytest.raises(IngestError):
        ingest_text(write(tmp / "empty.md", "   \n\n"), "Crypto", db, emb, idx)
    (tmp / "blob.txt").write_bytes(b"\x00\x01\x02binary")
    with pytest.raises(IngestError):
        ingest_text(tmp / "blob.txt", "Crypto", db, emb, idx)
    assert db.execute("select count(*) from material").fetchone()[0] == 0


def test_ingest_path_dispatches_on_the_extension(env):
    db, emb, idx, tmp = env
    pdf = ingest_path(pf.with_toc(tmp / "book.pdf"), "Crypto", db, emb, idx)
    md = ingest_path(write(tmp / "n.md", MD), "Crypto", db, emb, idx)
    kinds = dict(db.execute("select id, kind from material"))
    assert kinds == {pdf: "pdf", md: "markdown"}
    with pytest.raises(IngestError):
        ingest_path(write(tmp / "photo.heic", "x"), "Crypto", db, emb, idx)


def test_a_folder_of_code_and_homework_becomes_one_material_per_file(env):
    db, emb, idx, tmp = env
    root = tmp / "course"
    write(root / "notes.md", MD)
    write(root / "src" / "rsa_tools.py", PY)
    write(root / "src" / "rsa.ts", TS)
    (root / "homework").mkdir(parents=True)
    pf.with_toc(root / "homework" / "sheet.pdf")
    write(root / "node_modules" / "lib" / "index.js", "function vendored() { return 1; }\n")
    write(root / ".git" / "config", "[core]\n")
    write(root / ".hidden.md", "# Secret\ntext\n")
    write(root / "image.png", "not text")
    report = ingest_folder(root, "Crypto", db, emb, idx)
    files = sorted(p.relative_to(root).as_posix() for p in report.added)
    assert files == ["homework/sheet.pdf", "notes.md", "src/rsa.ts", "src/rsa_tools.py"]
    assert db.execute("select count(*) from material").fetchone()[0] == 4
    assert {r[0] for r in db.execute("select status from material")} == {"ready"}
    assert [p.name for p, _ in report.skipped] == ["image.png"]


def test_upload_of_markdown_and_code_through_the_hub_api(data_dir, tmp_path, monkeypatch):
    from contextlib import closing

    from fastapi.testclient import TestClient

    from most.api.app import create_app
    from tests.unit.test_api import upload
    monkeypatch.setenv("MOST_PROFILE", "fake")
    app = create_app()
    with closing(app.state.rt.db), TestClient(app) as client:
        md = upload(client, write(tmp_path / "notes.md", MD))
        py = upload(client, write(tmp_path / "rsa_tools.py", PY))
        assert md["state"] == "done" and py["state"] == "done", (md, py)
        mats = {m["title"]: m for m in client.get("/api/library").json()["subjects"][0]["materials"]}
        assert mats["notes.md"]["kind"] == "markdown" and mats["rsa_tools.py"]["kind"] == "code"
        pdf = upload(client, pf.with_toc(tmp_path / "crypto-book.pdf"))  # no title in its metadata
        titles = {m["id"]: m["title"] for m in client.get("/api/library").json()["subjects"][0]["materials"]}
        assert titles[pdf["material_id"]] == "crypto-book"  # not the stored name with its hash
        assert [s["title"] for s in mats["notes.md"]["sections"]][:2] == ["notes", "Public Key Cryptography"]
        r = client.get(f"/api/materials/{md['material_id']}/file")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain") and "## RSA" in r.text
        hits = client.get("/api/search", params={"q": "pow(m, E, self.n)", "k": 5}).json()["hits"]
        assert hits and hits[0]["section"] == "KeyPair.encrypt()"
        with open(write(tmp_path / "photo.heic", "x"), "rb") as f:
            bad = client.post("/api/materials", files={"file": ("photo.heic", f, "image/heic")}, data={"subject": "Crypto"})
        assert bad.status_code == 415


def test_a_service_section_of_a_text_file_comes_back_from_its_lines(env):
    from most.library.ingest import set_section_kind
    db, emb, idx, tmp = env
    ingest_text(write(tmp / "crypto-notes.md", MD), "Crypto", db, emb, idx)
    ref = db.execute("select id from section where title = 'References'").fetchone()[0]
    assert set_section_kind(db, ref, "content", emb, idx) is True
    rows = db.execute("select page, text from chunk where section_id = ?", (ref,)).fetchall()
    assert [tuple(r) for r in rows] == [(13, "# References Rivest, Shamir, Adleman 1978.")]


def test_markdown_sections_keep_their_parent_headings():
    parts = split_file("# Kernel\nintro\n## Scheduling\ntext\n### Round Robin\nmore\n## Memory\nend\n", ".md", "os.md")
    paths = {p.title: p.path for p in parts}
    assert paths["Round Robin"] == ("Kernel", "Scheduling")
    assert paths["Memory"] == ("Kernel",)
    assert paths["Kernel"] == ()
