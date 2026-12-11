"""Builds small PDFs for tests with PyMuPDF."""
import pymupdf

LOREM = ("Public key cryptography uses a pair of keys. The modulus is the product of two primes. "
         "Euler's theorem gives the decryption exponent. ") * 4


def _page(doc, lines):
    page = doc.new_page()
    y = 72
    for size, text in lines:
        page.insert_textbox(pymupdf.Rect(72, y, 540, y + 400), text, fontsize=size)
        y += size * 2.2 if size > 12 else 160
    return page


def with_toc(path, chapters=(("Intro", 2), ("RSA", 3), ("Diffie-Hellman", 2))):
    doc = pymupdf.open()
    toc, page_no = [], 1
    for title, n in chapters:
        toc.append([1, title, page_no])
        for _ in range(n):
            _page(doc, [(10, f"{title}. " + LOREM)])
            page_no += 1
    doc.set_toc(toc)
    doc.save(path)
    return path


def with_headings(path, chapters=(("Modular Arithmetic", 2), ("Fourier Series", 2), ("Signals", 1))):
    doc = pymupdf.open()
    for title, n in chapters:
        _page(doc, [(22, title), (10, LOREM)])
        for _ in range(n - 1):
            _page(doc, [(10, LOREM)])
    doc.save(path)
    return path


def plain(path, pages=12):
    doc = pymupdf.open()
    for _ in range(pages):
        _page(doc, [(10, LOREM)])
    doc.save(path)
    return path


def images_only(path, pages=5):
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.draw_rect(pymupdf.Rect(100, 100, 400, 400), color=(0, 0, 0), fill=(0.5, 0.5, 0.5))
    doc.save(path)
    return path


def mostly_text(path, pages=20, empty=2):
    doc = pymupdf.open()
    for i in range(pages):
        if i < empty:
            doc.new_page()
        else:
            _page(doc, [(10, LOREM)])
    doc.save(path)
    return path


def retrieval_corpus(path):
    """Small synthetic textbook with meaningfully different chapters for real-model acceptance."""
    chapters = [
        ("Public-Key Cryptography", "RSA uses public and private keys. Its modulus is a product of large primes. "
         "Shor's quantum algorithm would make integer factorization efficient and break RSA encryption."),
        ("Password Hashing", "Argon2 stores passwords with a unique random salt and an expensive work factor. "
         "This slows offline guessing after a database leak and defeats precomputed rainbow tables."),
        ("Fourier Series", "A periodic waveform is a sum of sine and cosine harmonics. Fourier coefficients "
         "describe amplitudes and phases in the frequency spectrum."),
        ("Nyquist Sampling", "A band-limited signal must be sampled above twice its highest frequency. "
         "Sampling too slowly causes aliasing and creates false lower frequencies."),
        ("Thermodynamic Entropy", "Entropy of an isolated system cannot decrease. Heat flows from hot to cold, "
         "and the Carnot limit bounds the efficiency of every heat engine."),
    ]
    doc = pymupdf.open()
    toc = []
    for page_no, (title, text) in enumerate(chapters, 1):
        toc.append([1, title, page_no])
        _page(doc, [(20, title), (10, (text + " ") * 4)])
    doc.set_toc(toc)
    doc.save(path)
    return path


def _runs(page, y, parts, size=10):
    """One line of mixed regular and bold runs on the same baseline."""
    x = 72
    for text, bold in parts:
        font = "hebo" if bold else "helv"
        page.insert_text((x, y), text, fontname=font, fontsize=size)
        x += pymupdf.get_text_length(text, fontname=font, fontsize=size)


def with_shared_pages(path):
    """Sections that begin mid-page, as in a real textbook: the end of one section, then the next heading.
    2.2's heading wraps over two lines of one block; a running header repeats 2.3's title in small bold type
    at the top of its page; 2.4 is in the table of contents but its title is printed nowhere."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    _runs(p1, 72, [("2.1 Hash Tables", 1)], 16)
    for i in range(5):
        _runs(p1, 110 + 16 * i, [(f"Hashing maps a key to a bucket of the table, line {i}.", 0)])
    p2 = doc.new_page()
    _runs(p2, 72, [("Collisions end the story of hashing: chaining keeps a list per bucket.", 0)])
    _runs(p2, 90, [("Open addressing probes the next free bucket instead of chaining.", 0)])
    p2.insert_textbox(pymupdf.Rect(72, 180, 330, 260), "2.2 Balanced Search Trees and Their Rotations",
                      fontname="hebo", fontsize=16)
    for i in range(4):
        _runs(p2, 280 + 16 * i, [(f"A red-black tree keeps its height logarithmic, line {i}.", 0)])
    p3 = doc.new_page()
    _runs(p3, 30, [("2.3 Graph Traversal", 1)], 8)
    _runs(p3, 72, [("Rotations finish the topic of balanced trees after an insertion.", 0)])
    _runs(p3, 300, [("2.3 Graph Traversal", 1)], 16)
    for i in range(4):
        _runs(p3, 340 + 16 * i, [(f"Breadth-first search visits the graph level by level, line {i}.", 0)])
    _runs(p3, 500, [("Depth-first search follows one branch to its end first.", 0)])
    p4 = doc.new_page()
    _runs(p4, 72, [("Topological order lists a directed acyclic graph by its edges.", 0)])
    _runs(p4, 300, [("2.5 Shortest Paths", 1)], 16)
    for i in range(4):
        _runs(p4, 340 + 16 * i, [(f"Dijkstra's algorithm settles the closest vertex first, line {i}.", 0)])
    doc.set_toc([[1, "2.1 Hash Tables", 1], [1, "2.2 Balanced Search Trees and Their Rotations", 2],
                 [1, "2.3 Graph Traversal", 3], [1, "2.4 Topological Sorting", 3], [1, "2.5 Shortest Paths", 4]])
    doc.save(path)
    return path


def with_code_spans(path):
    """A code line whose space is a run of its own, in another font, as syntax-highlighted listings are set."""
    doc = pymupdf.open()
    page = doc.new_page()
    _runs(page, 72, [("3.1 Functions", 1)], 16)
    x = 72
    for text, font in [("return", "cour"), (" ", "helv"), ("0;", "cour")]:
        page.insert_text((x, 110), text, fontname=font, fontsize=10)
        x += pymupdf.get_text_length(text, fontname=font, fontsize=10)
    for i in range(5):
        _runs(page, 130 + 16 * i, [(f"A function returns a value to its caller, line {i}.", 0)])
    doc.set_toc([[1, "3.1 Functions", 1]])
    doc.save(path)
    return path


def with_book_terms(path):
    """A chapter as textbooks print it: defined terms in bold inside the text, a heading in the middle of
    a page, and a Chapter Review with a Key Terms list (term in bold, definition after it)."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    _runs(p1, 72, [("1.1 Stacks", 1)], 16)
    _runs(p1, 110, [("A ", 0), ("stack", 1), (" is a collection; the ", 0), ("push operation", 1), (" adds.", 0)])
    _runs(p1, 130, [("Figure 1.2", 1), (" A stack of plates.", 0)], 8)
    _runs(p1, 150, [("a.", 1), (" first option", 0)])
    _runs(p1, 170, [("Name", 1)])
    _runs(p1, 190, [("The ", 0), ("LIFO", 1), (" rule holds. We ", 0), ("really", 1), (" mean it.", 0)])
    _runs(p1, 210, [("Part 1:", 1), (" Problem Solving", 1), (" opens the book.", 0)])
    _runs(p1, 230, [("Each abstract data type hides how it stores the elements.", 0)])
    for i in range(6):
        _runs(p1, 250 + 20 * i, [("Stacks keep the newest element on top of the older ones.", 0)])
    p2 = doc.new_page()
    _runs(p2, 72, [("Removing the top element uses ", 0), ("pop", 1), (" and returns it.", 0)])
    _runs(p2, 200, [("1.2 Queues", 1)], 16)
    _runs(p2, 240, [("A ", 0), ("queue (FIFO)", 1), (" serves in order. We enqueue items at the back.", 0)])
    _runs(p2, 256, [("Elements with ranks wait in a ", 0), ("priority", 1)])
    _runs(p2, 268, [("queue", 1), (" ordered by rank.", 0)])
    # Two bold spans with a visible gap but no space character between them, as some PDFs set words.
    p2.insert_text((72, 284), "temporal", fontname="hebo", fontsize=10)
    gap = 72 + pymupdf.get_text_length("temporal", fontname="hebo", fontsize=10) + 3
    p2.insert_text((gap, 284), "locality", fontname="hebo", fontsize=10)
    p2.insert_text((gap + pymupdf.get_text_length("locality", fontname="hebo", fontsize=10), 284),
                   " reuses recent items.", fontname="helv", fontsize=10)
    for i in range(6):
        _runs(p2, 300 + 20 * i, [("A queue lets the oldest waiting element leave first, then the next.", 0)])
    p3 = doc.new_page()
    _runs(p3, 72, [("Chapter Review", 1)], 16)
    _runs(p3, 110, [("Key Terms", 1)], 13)
    _runs(p3, 140, [("stack", 1), (" last-in first-out collection", 0)])
    _runs(p3, 160, [("enqueue", 1), (" adding an item to the back of a queue", 0)])
    _runs(p3, 180, [("deque", 1), (" double-ended queue", 0)])
    _runs(p3, 200, [("abstract data type (ADT)", 1), (" behaviour without storage", 0)])
    _runs(p3, 225, [("Summary", 1)], 13)
    _runs(p3, 250, [("not a term", 1), (" after the list ends", 0)])
    for i in range(6):
        _runs(p3, 280 + 20 * i, [("Stacks and queues order the elements they hold in opposite ways.", 0)])
    doc.set_toc([[1, "1.1 Stacks", 1], [1, "1.2 Queues", 2], [1, "Chapter Review", 3]])
    doc.save(path)
    return path


GERMAN = ("Ein Prozess ist ein Programm in Ausführung und verwaltet seinen eigenen Adressraum. "
          "Das Betriebssystem teilt die Rechenzeit zwischen den Prozessen auf. ")


def nested_script(path):
    """A German lecture script as LaTeX prints it: a cover with a generic big title and the course name in
    quotes, a three-level table of contents (leaves under bare titles like "Definition"), a reviewer's note in
    the right margin, emphasis in bold (a lowercase verb, an article phrase) next to real terms, a section
    with almost no text, and back matter ("Listings") that the table of contents leaves out."""
    doc = pymupdf.open()
    doc.set_metadata({"title": "Skript"})
    cover = doc.new_page()
    _runs(cover, 200, [("Skript", 1)], 18)
    _runs(cover, 240, [("«Grundlagen: Betriebssysteme und Systemsoftware»", 1)], 12)
    _runs(cover, 270, [("Technische Universität München", 0)], 12)
    p2 = doc.new_page()
    _runs(p2, 72, [("Kapitel 1 Grundlagen", 1)], 20)
    _runs(p2, 110, [("1.1 Rechensysteme", 1)], 16)
    _runs(p2, 140, [("1.1.1 Definition", 1)], 13)
    _runs(p2, 170, [("Ein ", 0), ("Rechensystem", 1), (" ist ein offenes System, das Programme ", 0), ("steuert", 1), (".", 0)])
    _runs(p2, 186, [("Das Betriebssystem ist ", 0), ("ein Programm", 1), (" und eine ", 0), ("Schnittstelle", 1), (".", 0)])
    p2.insert_text((480, 186), "Kirill :", fontname="hebo", fontsize=8)
    p2.insert_text((480, 196), "Link auf Treiber", fontname="helv", fontsize=8)
    for i in range(8):
        _runs(p2, 210 + 16 * i, [(f"Ein Rechensystem speichert Informationen und kommuniziert, Zeile {i}.", 0)])
    _runs(p2, 360, [("1.1.2 Struktur von Rechensystemen", 1)], 13)
    for i in range(8):
        _runs(p2, 390 + 16 * i, [(f"Die Von-Neumann-Architektur verbindet Rechenwerk und Speicher, Zeile {i}.", 0)])
    p3 = doc.new_page()
    _runs(p3, 72, [("1.2 Monitor-Konzept", 1)], 16)
    _runs(p3, 100, [("Out winter 2019", 0)])
    _runs(p3, 200, [("1.3 Prozesse", 1)], 16)
    for i in range(10):
        _runs(p3, 230 + 16 * i, [(GERMAN[:70] + f" Zeile {i}.", 0)])
    _runs(p3, 400, [("Er dient der allgemeinen ", 0), ("Informati-", 1)])  # a bold word hyphenated at the line end
    _runs(p3, 412, [("onsverarbeitung", 1), (" im ", 0), ("Kernel Mode", 1), (" und ist ", 0), ("preemptive", 1), (".", 0)])
    _runs(p3, 428, [("Das ist ", 0), ("sehr flexibel", 1), (" und der Prozess wird ", 0), ("nicht unterbrochen", 1), (".", 0)])
    p4 = doc.new_page()
    _runs(p4, 72, [("Listings", 1)], 20)
    _runs(p4, 110, [("2.1 fork-Beispiel . . . . . . . . . . . . 42", 0)])
    _runs(p4, 126, [("Kirill Link auf Treiber . . . . . . . . . . 15", 0)])
    doc.set_toc([[1, "Grundlagen", 2], [2, "Rechensysteme", 2], [3, "Definition", 2],
                 [3, "Struktur von Rechensystemen", 2], [2, "Monitor-Konzept", 3], [2, "Prozesse", 3]])
    doc.save(path)
    return path


def with_preface(path):
    """A textbook whose preface is a chapter of its own in the table of contents: its pages describe the
    book (feature boxes in bold), not the subject."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    _runs(p1, 72, [("Preface", 1)], 20)
    _runs(p1, 110, [("About OpenStax", 1)], 14)
    for i in range(6):
        _runs(p1, 140 + 16 * i, [("Each chapter has a ", 0), ("Link to Learning", 1), (f" box with a website, line {i}.", 0)])
    p2 = doc.new_page()
    _runs(p2, 72, [("1.1 Stacks", 1)], 16)
    for i in range(6):
        _runs(p2, 110 + 16 * i, [("A ", 0), ("stack", 1), (f" keeps the newest element on top, line {i}.", 0)])
    doc.set_toc([[1, "Preface", 1], [2, "About OpenStax", 1], [1, "1.1 Stacks", 2]])
    doc.save(path)
    return path


def slide_deck(path):
    """Lecture slides exported to PDF: no table of contents, one big title per slide, a cover slide, an
    agenda slide repeated between parts, and a closing "Fragen?" slide. The PDF's title metadata comes from
    someone else's template. Every slide carries the university's name at the top and the course in the footer."""
    doc = pymupdf.open(width=780, height=540)
    doc.set_metadata({"title": "Vorlesung Rechnernetze Prof. Jemand Anderes - Organisation"})

    def new_slide():
        page = doc.new_page(width=780, height=540)
        _runs(page, 24, [("Technische Universität München", 0)], 9)
        _runs(page, 525, [(f"Vorlesung IT-Sicherheit, WS 26/27, Kapitel 4: Zertifikate {doc.page_count}", 0)], 9)
        return page

    def slide(title, lines):
        page = new_slide()
        _runs(page, 60, [(title, 1)], 24)
        for i, text in enumerate(lines):
            _runs(page, 120 + 22 * i, [(text, 0)], 14)

    slide("IT-Sicherheit (IN0042)", ["Kapitel 4: Zertifikate und PKI", "Technische Universität München"])
    agenda = ["1. Erzeugen: Schlüsselpaar beim Inhaber", "2. Registrieren: Identität prüfen",
              "3. Zertifizieren: Zertifikat ausstellen", "4. Speichern: privaten Schlüssel schützen",
              "5. Widerrufen: Zertifikate vorzeitig für ungültig erklären"]
    slide("Landkarte für heute: der Lebenszyklus", agenda)
    slide("Wo sind wir? Schritte 1 bis 3", agenda)
    slide("Wie entsteht ein Zertifikat?", ["Alice erzeugt ihr Schlüsselpaar selbst und reicht den öffentlichen",
                                           "Schlüssel bei der Registrierungsstelle ein. Die Zertifizierungsstelle",
                                           "signiert Identität und Schlüssel, das Ergebnis ist das Zertifikat."])
    slide("Wo sind wir? Schritt 4", agenda)
    slide("Wo liegt der private Schlüssel?", ["Datei, Chipkarte, Sicherheitschip oder Hardware-Sicherheitsmodul:",
                                              "der Schlüssel wird nicht ausgelesen, der Chip rechnet selbst damit.",
                                              "Ein Angreifer kann ihn benutzen, aber nicht kopieren."])
    # Slides set whole phrases in bold for emphasis: a date, a verb phrase, an article phrase next to a real term.
    page = new_slide()
    _runs(page, 60, [("Wem vertraut der Browser?", 1)], 24)
    _runs(page, 120, [("Der ", 0), ("Root Store", 1), (" enthält Wurzeln; ", 0), ("jeden Namen", 1),
                      (" darf jede CA bestätigen.", 0)], 14)
    _runs(page, 142, [("Seit dem ", 0), ("20. September 2011", 1), (" ist klar: ", 0),
                      ("gehackt wurde der Prozess", 1), (", nicht die Mathematik.", 0)], 14)
    _runs(page, 164, [("Der Schlüssel wird ", 0), ("nicht ausgelesen", 1), (" und bleibt im Chip.", 0)], 14)
    slide("Fragen?", ["Prof. Dr. Beispiel", "Lehrstuhl für Sicherheit"])
    doc.save(path)
    return path


def with_chapter_headers(path, pages=12):
    """A textbook whose running header names the current chapter or section, so its words change every few
    pages: small bold type in the same place on every page, above body text that starts in the top band too.
    Two pages carry a footnote in small regular type at the bottom."""
    doc = pymupdf.open()
    chapters = ["Hash Tables", "Search Trees", "Graph Traversal"]
    for n in range(1, pages + 1):
        page = doc.new_page()
        chapter = (n - 1) // 4
        header = (f"{n}     {chapter + 1} • {chapters[chapter]}" if n % 2 == 0
                  else f"{chapter + 1}.{n % 4 + 1} • {chapters[chapter]} in Practice     {n}")
        page.insert_text((50 if n % 2 == 0 else 400, 32), header, fontname="hebo", fontsize=7.5)
        for i in range(30):
            _runs(page, 72 + 16 * i, [(f"Body text of page {n} about {chapters[chapter].lower()}, line {i}.", 0)])
        if n in (3, 7):
            page.insert_text((72, 720 + 4 * n), f"{n} A footnote citing a paper from 2019.", fontname="helv",
                             fontsize=7.5)
    doc.save(path)
    return path
