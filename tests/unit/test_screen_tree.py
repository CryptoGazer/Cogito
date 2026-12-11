"""Card texts from the browser's accessibility tree (option 2, docs/4-dev-plan.md «Очередь 2026-12-11», item 6):
on a YouTube grid every card's title link carries the exact, full title and its rect on screen (spike 10г). Made-up
titles; rects as Firefox gives them, in screen pixels; a link's address when the browser gives it."""
from most.live.kind import Screen
from most.screen.items import Box
from most.screen.tree import card_items, tree_items

CONTENT = (0, 112, 1920, 1032)   # the page under the browser's toolbars, on screen
GRID = Screen("feed", "youtube", "grid")


def test_card_titles_become_items_with_boxes_in_the_frame():
    links = [("How rockets reach orbit without falling back", (300, 500, 700, 540), None),
             ("Ten minute pasta for busy evenings", (760, 500, 1160, 540), None)]
    items = card_items(links, CONTENT)
    assert [i.text_seen for i in items] == ["How rockets reach orbit without falling back",
                                           "Ten minute pasta for busy evenings"]
    assert items[0].box == Box(300, 388, 400, 40) and items[0].kind == "video"


def test_menus_and_channel_names_are_not_cards():  # a browser that gives no link addresses: 3+ words
    links = [("Home", (12, 120, 228, 160), None), ("Some Channel", (300, 560, 420, 580), None), ("Music", (300, 130, 360, 160), None),
             ("Why the sky turns red at sunset", (300, 500, 700, 540), None)]
    assert [i.text_seen for i in card_items(links, CONTENT)] == ["Why the sky turns red at sunset"]


def test_cards_scrolled_out_of_the_page_are_not_seen():
    links = [("A card above the visible page", (300, 20, 700, 60), None),
             ("A card below the visible page", (300, 1100, 700, 1140), None),
             ("A card that is on the page", (300, 500, 700, 540), None)]
    assert [i.text_seen for i in card_items(links, CONTENT)] == ["A card that is on the page"]


def test_the_side_menu_column_next_to_home_is_dropped():
    # subscriptions in YouTube's guide: «<channel> New content available.» under Home, in the same column
    links = [("Home", (12, 120, 228, 160), None), ("Shorts", (12, 160, 228, 200), None),
             ("Daily Science Bits New content available.", (12, 600, 228, 640), None),
             ("Why the sky turns red at sunset", (300, 500, 700, 540), None)]
    assert [i.text_seen for i in card_items(links, CONTENT)] == ["Why the sky turns red at sunset"]


def test_without_the_home_anchor_no_column_is_dropped():
    links = [("A card at the far left of the page", (12, 500, 228, 540), None)]
    assert len(card_items(links, CONTENT)) == 1


def test_the_video_length_after_the_title_is_cut():
    links = [("How rockets reach orbit 22 minutes", (300, 300, 700, 340), None),
             ("A whole lecture on entropy 1 hour, 5 minutes", (300, 400, 700, 440), None),
             ("Short clip of a bridge resonance 3 minutes, 12 seconds", (300, 500, 700, 540), None),
             ("Fast fact about magnets 45 seconds", (300, 600, 700, 640), None)]
    assert [i.text_seen for i in card_items(links, CONTENT)] == [
        "How rockets reach orbit", "A whole lecture on entropy", "Short clip of a bridge resonance",
        "Fast fact about magnets"]


def test_the_same_title_twice_is_one_card():
    links = [("Why the sky turns red at sunset", (300, 300, 700, 500), None),
             ("Why the sky turns red at sunset", (300, 500, 700, 540), None)]
    assert len(card_items(links, CONTENT)) == 1


def test_only_screens_with_a_tree_reader_use_it():
    links = [("Why the sky turns red at sunset", (300, 500, 700, 540), None)]
    assert [i.text_seen for i in tree_items(GRID, links, CONTENT)] == ["Why the sky turns red at sunset"]
    assert tree_items(Screen("feed", "youtube", "video", "/watch?v=x"), links, CONTENT) is None
    assert tree_items(Screen("feed", "instagram", "feed"), links, CONTENT) is None
    assert tree_items(GRID, None, CONTENT) is None


def test_with_link_addresses_only_videos_and_shorts_are_cards():
    # Firefox, owner's YouTube 2026-12-11: channel names of 3 words and side-menu items without an address slipped
    # through the word rule; the address tells a card exactly
    links = [("Home", (12, 120, 228, 160), "https://www.youtube.com/"),
             ("Daily Science Bits New content available.", (12, 325, 216, 365), ""),
             ("Grow with care!", (720, 1007, 845, 1024), "https://www.youtube.com/@growwithcare"),
             ("Movies and TV shows", (12, 807, 216, 847), "https://www.youtube.com/feed/storefront"),
             ("Why the sky turns red at sunset 21 minutes", (1132, 960, 1484, 1004), "https://www.youtube.com/watch?v=a1"),
             ("Bridge resonance", (264, 600, 487, 644), "https://www.youtube.com/shorts/b2")]
    assert [i.text_seen for i in card_items(links, CONTENT)] == ["Why the sky turns red at sunset", "Bridge resonance"]


def test_the_thumbnail_and_the_title_of_one_card_are_one_box_around_both():
    links = [("Why the sky turns red at sunset 21 minutes", (300, 300, 700, 525), "https://www.youtube.com/watch?v=a1"),
             ("Why the sky turns red at sunset", (300, 540, 700, 584), "https://www.youtube.com/watch?v=a1")]
    items = card_items(links, CONTENT)
    assert len(items) == 1 and items[0].box == Box(300, 188, 400, 284)
