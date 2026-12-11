"""Which tab of a browser window is in front, and its address (docs/bugs.md #62): Firefox keeps every tab's document
in the accessibility tree; the active one is named like the window title. A fake tree stands in for the real one."""
from most.live.windows import _BrowserCache, active_document


def test_the_document_named_like_the_window_title_is_the_active_tab():
    docs = ["New Tab", "YouTube", "Inbox"]
    assert active_document(docs, "YouTube — Mozilla Firefox") == 1
    assert active_document(docs, "Inbox - Google Chrome") == 2


def test_the_longest_matching_name_wins():
    assert active_document(["YouTube", "YouTube - Music"], "YouTube - Music — Mozilla Firefox") == 1


def test_no_document_named_like_the_title_is_none():
    assert active_document(["New Tab", ""], "Mozilla Firefox") is None


class FakeTree:
    """One browser window: documents with a name, a rect and a value (the tab's address); an address bar."""

    def __init__(self, docs, bar="youtube.com/watch"):
        self.docs, self.bar, self.finds, self.bar_reads = docs, bar, 0, 0

    def documents(self, hwnd):
        self.finds += 1
        return list(self.docs)

    def address_bar(self, hwnd):
        return "bar"

    def name(self, el):
        return el["name"]

    def rect(self, el):
        return el.get("rect", (0, 112, 1920, 1152))

    def links(self, el):
        return el["links"]

    def value(self, el):
        if el == "bar":
            self.bar_reads += 1
            return self.bar
        return el.get("value")


def doc(name, value, rect=(0, 112, 1920, 1152), links=()):
    return {"name": name, "value": value, "rect": rect, "links": list(links)}


def test_the_address_is_the_active_documents_own_not_the_address_bar():
    # owner's Firefox, 2026-12-11: the bar said /watch while the YouTube home page was open
    tree = FakeTree([doc("New Tab", "about:newtab", (0, 112, 1920, 1300)), doc("YouTube", "https://www.youtube.com/")])
    url, rect = _BrowserCache(tree).read(1, "YouTube — Mozilla Firefox")
    assert url == "https://www.youtube.com/" and rect == (0, 112, 1920, 1152)
    assert tree.bar_reads == 0


def test_switching_tabs_picks_the_other_known_document_without_searching_the_tree_again():
    tree = FakeTree([doc("YouTube", "https://www.youtube.com/"), doc("Inbox", "https://mail.example.org/")])
    cache = _BrowserCache(tree)
    cache.read(1, "YouTube — Mozilla Firefox")
    assert cache.read(1, "Inbox — Mozilla Firefox")[0] == "https://mail.example.org/"
    assert cache.read(1, "Inbox — Mozilla Firefox")[0] == "https://mail.example.org/"
    assert tree.finds == 1


def test_a_new_tab_not_yet_known_is_found_by_searching_again():
    tree = FakeTree([doc("YouTube", "https://www.youtube.com/")])
    cache = _BrowserCache(tree)
    cache.read(1, "YouTube — Mozilla Firefox")
    tree.docs.append(doc("Shorts", "https://www.youtube.com/shorts/abc"))
    assert cache.read(1, "Shorts — Mozilla Firefox")[0] == "https://www.youtube.com/shorts/abc"
    assert tree.finds == 2


def test_a_document_with_no_address_falls_back_to_the_address_bar():
    tree = FakeTree([doc("Some app", None)], bar="example.org/app")
    assert _BrowserCache(tree).read(1, "Some app - Google Chrome")[0] == "example.org/app"


def test_no_title_match_takes_the_largest_document():
    tree = FakeTree([doc("a", "https://a.example/", (0, 0, 10, 10)), doc("b", "https://b.example/", (0, 0, 100, 100))])
    assert _BrowserCache(tree).read(1, "Mozilla Firefox")[0] == "https://b.example/"


def test_a_tree_that_breaks_is_searched_again_once_and_then_gives_nothing():
    class Broken(FakeTree):
        def documents(self, hwnd):
            self.finds += 1
            raise OSError("element not available")

    tree = Broken([])
    assert _BrowserCache(tree).read(1, "YouTube — Mozilla Firefox") == (None, None)
    assert tree.finds == 2


def test_the_links_are_read_from_the_tab_in_front_only():
    card = ("Why the sky turns red at sunset", (300, 500, 700, 540), "https://www.youtube.com/watch?v=a1")
    tree = FakeTree([doc("New Tab", "about:newtab", links=[("Some pinned site", (0, 0, 9, 9), "https://example.org/")]),
                     doc("YouTube", "https://www.youtube.com/", links=[card])])
    assert _BrowserCache(tree).links(1, "YouTube — Mozilla Firefox") == [card]


def test_links_of_a_tree_that_breaks_are_none():
    class Broken(FakeTree):
        def links(self, el):
            raise OSError("element not available")

    assert _BrowserCache(Broken([doc("YouTube", "https://www.youtube.com/")])).links(1, "YouTube — Mozilla Firefox") is None
