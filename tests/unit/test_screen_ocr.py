"""OCR (M4, T4.3): the fallback when the VLM is busy or down, and exact boxes for the highlight."""
import sys

import pytest

from most.screen.items import Box, ScreenItem
from most.screen.ocr import Line, Word, blocks, clean_line, is_ui_junk, merge_languages, read_lines, refine_boxes

W, H = 1920, 1080


@pytest.mark.parametrize("text", ["Like", "Reply", "Share", "Subscribe", "1.2M views", "1.2M views • 3 days ago",
                                  "3 days ago", "12:34", "1:02:03", "15K", "Show more", "Translate"])
def test_interface_words_are_junk(text):
    assert is_ui_junk(text)


@pytest.mark.parametrize("text", ["Carnot cycle explained", "Share your notes on entropy", "3 ways to learn RSA"])
def test_content_is_not_junk(text):
    assert not is_ui_junk(text)


def card(col, row, title):
    """One YouTube card of a 3-column grid: the title under the thumbnail, the channel, views and age."""
    x, y = 40 + col * 620, 40 + row * 480
    return [Line(title, Box(x, y + 340, 560, 26)), Line(f"Channel {col}{row}", Box(x, y + 372, 200, 22)),
            Line("1.2M views • 3 days ago", Box(x, y + 398, 260, 22))]


def test_a_youtube_grid_becomes_one_item_per_card():
    titles = [["Carnot cycle explained", "Cats vs cucumbers", "RSA in 5 minutes"],
              ["Fourier series intuition", "Top 10 pizza places", "Why is the sky blue"]]
    lines = [l for r in range(2) for c in range(3) for l in card(c, r, titles[r][c])]
    items = blocks(lines, W, H)
    assert len(items) == 6
    first = next(i for i in items if i.text_seen.startswith("Carnot"))
    assert first.text_seen == "Carnot cycle explained Channel 00"  # views and age are dropped
    assert first.box == Box(40, 380, 560, 54)
    assert all(i.kind == "other" and i.topic == "" for i in items)


def test_a_full_screen_post_is_one_item():
    lines = [Line("When you finally understand", Box(700, 800, 500, 30)),
             Line("the Fourier transform", Box(700, 836, 400, 30)), Line("#math #physics", Box(700, 872, 200, 24))]
    items = blocks(lines, W, H)
    assert len(items) == 1 and items[0].text_seen == "When you finally understand the Fourier transform #math #physics"


def test_lines_with_no_word_are_not_items():
    assert blocks([Line("12:34", Box(0, 0, 50, 20)), Line("•", Box(0, 300, 10, 10))], W, H) == []


def test_a_vlm_box_is_tightened_to_the_ocr_lines_of_its_text():
    vlm = [ScreenItem(text_seen="Carnot cycle explained", box=Box(30, 360, 600, 120)),
           ScreenItem(text_seen="something OCR did not see", box=Box(700, 360, 500, 100))]
    lines = [Line("Carnot cycle", Box(40, 380, 200, 26)), Line("explained", Box(40, 410, 150, 26)),
             Line("Carnot cycle explained", Box(1300, 900, 300, 26))]  # the same words elsewhere: not this item
    got = refine_boxes(vlm, lines)
    assert got[0].box == Box(40, 380, 200, 56)
    assert got[1].box == Box(700, 360, 500, 100)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows OCR")
def test_windows_ocr_reads_english_and_russian_on_one_frame():
    pytest.importorskip("winocr")
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except OSError:
        pytest.skip("no Arial")
    img = Image.new("RGB", (900, 200), "white")
    d = ImageDraw.Draw(img)
    d.text((20, 20), "Carnot cycle explained", fill="black", font=font)
    d.text((480, 20), "Свёртка сигналов", fill="black", font=font)
    texts = [l.text for l in read_lines(img)]
    assert "Carnot cycle explained" in texts and "Свёртка сигналов" in texts


def test_the_meta_line_a_little_lower_still_belongs_to_its_card():
    lines = [Line("My cat vs a cucumber", Box(661, 434, 365, 20)), Line("Channel 2", Box(661, 494, 74, 14))]  # 2 line heights lower, as on the live check
    assert [i.text_seen for i in blocks(lines, W, H)] == ["My cat vs a cucumber Channel 2"]


def test_a_lone_word_is_not_a_post():
    lines = [Line("VideoTube", Box(24, 20, 110, 16)), Line("Search", Box(171, 20, 71, 16)),
             Line("Channel 6", Box(1281, 974, 74, 12))]
    assert blocks(lines, W, H) == []


# ---------- word by word: Windows OCR reads one language per call and swaps letters for look-alikes (#31) ----------

def readings(*variants, x=20, y=20, h=24):
    """The same words read in several languages: the boxes come from the first reading, as on screen."""
    first = variants[0].split()
    boxes, cx = [], x
    for w in first:
        boxes.append(Box(cx, y, 13 * len(w), h))
        cx += 13 * len(w) + 10
    out = []
    for v in variants:
        ws = v.split()
        assert len(ws) == len(boxes)
        out.append([Word(t, b) for t, b in zip(ws, boxes)])
    return out


def merged(*variants, **kw):
    return [l.text for l in merge_languages(readings(*variants, **kw))]


def test_an_english_line_stays_english():
    assert merged("Carnot cycle explained", "Carnot cycle explained") == ["Carnot cycle explained"]
    assert merged("3 days ago", "З days адо") == ["3 days ago"]
    assert merged("why no heat engine reaches 100%", "why по heat engine reaches 100%") == ["why no heat engine reaches 100%"]


def test_a_russian_line_stays_russian():
    assert merged("CBéPTKa CTHaJIOB", "Свёртка сигналов") == ["Свёртка сигналов"]


def test_a_german_umlaut_is_kept():
    assert merged("Zeitabhängige Felder", "Zeitabh5ngige Felder") == ["Zeitabhängige Felder"]


def test_a_mixed_caption_is_read_word_by_word():
    # Russian with English words, as people write: each word in its own alphabet
    en = "neVITMH B Texe))) ouraring))) garmin))) secure attachment B Teopnn)))"
    ru = "дейтинг в техе))) оигагіпд))) дагтіп))) ѕесиге аttасhмепt в теории)))"
    assert merged(en, ru) == ["дейтинг в техе))) ouraring))) garmin))) secure attachment в теории)))"]


def test_two_lines_read_apart_differently_are_not_doubled():
    # one reading splits the caption into two lines, the other into one; words decide, not lines
    en = readings("secure attachment", x=20, y=20)[0] + readings("let's see where it goes", x=20, y=50)[0]
    ru = readings("ѕесиге аttасhмепt", x=20, y=20)[0] + readings("lеt'ѕ ѕее whеге it gоеѕ", x=20, y=50)[0]
    assert [l.text for l in merge_languages([en, ru])] == ["secure attachment", "let's see where it goes"]


def test_a_word_only_one_language_saw_is_kept():
    got = merge_languages([[Word("only", Box(0, 0, 50, 20))], [Word("только", Box(0, 500, 80, 20))]])
    assert sorted(l.text for l in got) == ["only", "только"]


def test_words_on_one_baseline_make_one_line_and_far_words_another():
    words = [Word("left", Box(0, 0, 50, 20)), Word("words", Box(60, 2, 60, 20)),
             Word("other", Box(900, 0, 60, 20)), Word("column", Box(970, 0, 70, 20))]
    assert [l.text for l in merge_languages([words])] == ["left words", "other column"]


# ---------- the apps' own words: Instagram, Telegram, YouTube ----------

@pytest.mark.parametrize("text", [
    "made.up_user • 1 w Suggested for you", "someone_else • 6 d Original audio", "Liked by another.name and others",
    "View all 12 comments", "Add a comment…", "Follow", "Sponsored", "Paid partnership", "For you Following",
    "@handle.one", "Reply", "See translation",
])
def test_app_lines_clean_to_nothing(text):
    assert clean_line(text) == ""


def test_handles_and_counts_are_cleaned_from_a_line():
    assert clean_line("For you Following @some.handle Carnot cycle in one minute") == "Carnot cycle in one minute"
    assert clean_line("let's see where it goes 0 067") == "let's see where it goes"


def test_an_instagram_header_is_not_a_post():
    lines = [Line("For you Following madeup @some.handle", Box(220, 120, 80, 14)),
             Line("made.up_user • 1 w Suggested for you", Box(260, 160, 50, 12)),
             Line("When you finally get the Fourier transform", Box(260, 300, 140, 14)),
             Line("Liked by another.name and others", Box(260, 330, 120, 12))]
    assert [i.text_seen for i in blocks(lines, 1000, 600)] == ["When you finally get the Fourier transform"]



def test_words_far_apart_on_one_baseline_are_separate_lines():
    # a site header: «VideoTube» and «Search» are two buttons, not the two words of one line
    words = [Word("VideoTube", Box(24, 20, 110, 16)), Word("Search", Box(171, 20, 71, 16))]
    assert [l.text for l in merge_languages([words])] == ["VideoTube", "Search"]


# ---------- page furniture: filter chips, side menus, nav words (owner's YouTube home, 2026-12-10) ----------

def test_a_row_of_filter_chips_is_not_posts():
    chips = ["All", "Custom feed", "Espresso Machine", "Old Western Games", "Musical Theatre", "Television series"]
    lines = [Line(t, Box(200 + 170 * i, 100, 140, 18)) for i, t in enumerate(chips)]
    assert blocks(lines, W, H) == []


def test_a_side_menu_is_not_a_post():
    menu = ["Home", "Shorts", "Subscriptions", "Your channel", "History", "Watch later", "Liked videos", "Downloads"]
    lines = [Line(t, Box(20, 120 + 34 * i, 120, 18)) for i, t in enumerate(menu)]
    assert blocks(lines, W, H) == []


def test_a_card_with_a_short_title_stays():
    lines = [Line("Pour-over coffee basics", Box(300, 500, 300, 20)), Line("Some Coffee Channel", Box(300, 526, 180, 16)),
             Line("15K views • 2 days ago", Box(300, 546, 180, 16))]
    assert [i.text_seen for i in blocks(lines, W, H)] == ["Pour-over coffee basics Some Coffee Channel"]


def test_a_short_with_a_one_line_title_stays():
    lines = [Line("Five minutes and nothing is dripping", Box(1500, 700, 220, 18)), Line("3.7K views", Box(1500, 724, 80, 16))]
    assert [i.text_seen for i in blocks(lines, W, H)] == ["Five minutes and nothing is dripping"]


@pytest.mark.parametrize("text", ["Home", "Shorts", "Subscriptions", "Explore", "Create", "+ Create", "Trending"])  # not Library: #36
def test_nav_words_are_junk(text):
    assert is_ui_junk(text)


def test_a_big_screenshot_is_read_at_1080p_scale():
    from most.screen.ocr import _fit
    assert _fit((2560, 1440), 1920) == (1920, 1080, 4 / 3)
    assert _fit((1920, 1080), 1920) == (1920, 1080, 1.0)


def test_a_sticky_chip_row_does_not_stick_to_the_titles_below():
    # after a scroll YouTube's chip bar sits right above the next row of titles (owner's Firefox, 2026-12-10)
    chips = [Line(t, Box(300 + 180 * i, 60, 120, 18)) for i, t in enumerate(["Espresso Machine", "News", "Media theories", "Television series"])]
    titles = [Line("Wait til you see him purge the steam arm", Box(300, 84, 300, 20)), Line("Some Channel", Box(300, 108, 120, 16)),
              Line("I was wrong about dripper geometry", Box(840, 84, 300, 20)), Line("Other Channel", Box(840, 108, 120, 16))]
    got = sorted(i.text_seen for i in blocks(chips + titles, W, H))
    assert got == ["I was wrong about dripper geometry Other Channel", "Wait til you see him purge the steam arm Some Channel"]


@pytest.mark.parametrize("text", ["More from YouTube", "YouTube Premium", "YouTube Labs", "YouTube Music", "Report history",
                                  "Watch later", "Liked videos", "Your channel"])
def test_youtube_side_menu_items_are_junk(text):
    assert is_ui_junk(text)


# ---------- review, bugs #35-37 ----------

def test_a_big_multiline_caption_of_a_short_is_not_a_menu():  # #35
    lines = [Line(t, Box(80, 300 + 60 * i, 560, 50)) for i, t in
             enumerate(["Discrete Fourier", "transform and", "Parseval convolution", "theorem"])]
    assert [i.text_seen for i in blocks(lines, 720, 1280)] == ["Discrete Fourier transform and Parseval convolution theorem"]


@pytest.mark.parametrize("text", ["History 101", "History 1914", "Audio Library", "Search 2.1", "Join the study group"])
def test_study_titles_with_app_words_are_kept(text):  # #36
    assert clean_line(text) == text


def test_a_ratio_is_not_a_duration():  # #36
    assert clean_line("Time ratio 1:20 in scale") == "Time ratio 1:20 in scale"
    assert clean_line("12:34") == ""


def test_one_letter_noise_does_not_shrink_or_stretch_a_box():  # #37
    item = ScreenItem(text_seen="Fourier signal processing explained", box=Box(100, 100, 320, 260))
    noise = [Line("A", Box(110, 110, 16, 16))]
    assert refine_boxes([item], noise)[0].box == Box(100, 100, 320, 260)
    loose = ScreenItem(text_seen="Fourier signal processing explained", box=None)
    corners = [Line("a", Box(0, 0, 10, 10)), Line("l", Box(1900, 1060, 10, 10)), Line("Fourier signal processing", Box(500, 500, 300, 24))]
    assert refine_boxes([loose], corners)[0].box == Box(500, 500, 300, 24)


def test_a_trailing_period_from_ocr_does_not_drop_a_line_of_the_title():  # #37
    item = ScreenItem(text_seen="Discrete Fourier transform and Parseval convolution", box=Box(100, 100, 400, 100))
    lines = [Line("Discrete Fourier transform and", Box(110, 110, 300, 24)), Line("Parseval convolution.", Box(110, 140, 220, 24))]
    assert refine_boxes([item], lines)[0].box == Box(110, 110, 300, 54)


# ---------- a pasted full-screen shot: the browser's own bars are not posts (owner's Probe, 2026-12-10) ----------

def test_browser_tabs_address_and_bookmarks_are_cut_off_a_pasted_screenshot():
    tabs = [Line(t, Box(40 + 260 * i, 10, 220, 16)) for i, t in
            enumerate(["I was wrong about Drip X", "Implace Nacht Kit", "Instagram", "Calendar scheduling software"])]
    address = [Line("www.youtube.com", Box(300, 56, 140, 18))]
    bookmarks = [Line(t, Box(10 + 230 * i, 90, 200, 16)) for i, t in
                 enumerate(["Import bookmarks", "Blockkurs Englisch Ende", "Lineare Algebra fuer Physiker", "Publikationen der Uni"])]
    card = [Line("The Carnot cycle explained in ten minutes", Box(300, 500, 400, 22)), Line("Some Physics Channel", Box(300, 528, 180, 16))]
    assert [i.text_seen for i in blocks(tabs + address + bookmarks + card, 1920, 1080)] == [
        "The Carnot cycle explained in ten minutes Some Physics Channel"]


def test_without_an_address_line_nothing_is_cut():
    lines = [Line("When you finally understand the Fourier transform", Box(300, 20, 500, 22))]
    assert len(blocks(lines, 1920, 1080)) == 1


@pytest.mark.parametrize("address", ["@ www.youtube.com", "a youtube.com/watch?v=abc", "© www.instagram.com/", "youtube.com"])
def test_the_address_line_is_found_with_the_icon_ocr_reads_before_it(address):
    # the site icon left of the address comes back as «@», «©» or a letter (owner's Firefox, 2026-12-10)
    tabs = [Line("Branches some project", Box(40, 10, 220, 16)), Line("Implace Nacht Kit", Box(300, 10, 200, 16))]
    bar = [Line(address, Box(280, 56, 200, 18))]
    bookmarks = [Line(t, Box(10 + 230 * i, 90, 200, 16)) for i, t in enumerate(["Import bookmarks", "Lineare Algebra", "Gmail"])]
    card = [Line("The Carnot cycle explained in ten minutes", Box(300, 500, 400, 22)), Line("Some Physics Channel", Box(300, 528, 180, 16))]
    assert [i.text_seen for i in blocks(tabs + bar + bookmarks + card, 1920, 1080)] == [
        "The Carnot cycle explained in ten minutes Some Physics Channel"]


# ---------- the owner's real Firefox window with YouTube (geometry kept, texts made up), 2026-12-10 ----------

FF_TABS = [Line("Branches", Box(58, 22, 76, 16)), Line("Some Kit Page", Box(264, 25, 106, 13)),
           Line("Messages", Box(777, 25, 51, 13)), Line("I was wrong about a dripper", Box(1312, 25, 141, 13))]
FF_ADDRESS = [Line("е v mwv.youtube.com/watch?v =AbCdEf123", Box(281, 64, 306, 18)), Line("OVPN о", Box(1761, 64, 83, 17))]
FF_BOOKMARKS = [Line("В 281", Box(312, 98, 38, 16)), Line("Algo-a", Box(531, 102, 42, 13)), Line("Gmau", Box(875, 102, 30, 10)),
                Line("Публикации", Box(934, 102, 68, 12)), Line("Stud-", Box(1199, 102, 26, 10))]
YT_GUIDE = [Line(t, Box(x, y, w, 12)) for t, x, y, w in [
    ("Subscriptions >", 32, 307, 118), ("made-up channel I-L", 81, 348, 108), ("Э Made Up Math", 32, 381, 129),
    ("You >", 31, 452, 48), ("History", 81, 492, 44), ("Playlists", 81, 531, 51), ("Watch Later", 80, 572, 75),
    ("Liked videos", 81, 611, 76), ("Your videos", 80, 651, 72), ("Downloads", 81, 692, 69), ("Explore", 32, 753, 53),
    ("Music", 81, 789, 37), ("Movies & TV", 81, 829, 77), ("Live", 81, 868, 24), ("Show more", 80, 909, 70),
    ("More from YouTube", 32, 970, 143), ("YouTube Premium", 80, 1005, 114), ("YouTube Music", 80, 1046, 96),
    ("www.youtube.com/shorts/AbC", 11, 1145, 200)]]
YT_CARDS = [Line("Cutlets and the trolley problem: eating in silence", Box(317, 497, 301, 14)), Line("49k 9 hr ago", Box(317, 520, 90, 12)),
            Line("A made up crime series episode about a dud", Box(728, 495, 234, 14)), Line("Some Channel", Box(728, 518, 100, 12))]


def test_the_real_firefox_bars_are_cut_with_a_misread_address():
    texts = sorted(i.text_seen for i in blocks(FF_TABS + FF_ADDRESS + FF_BOOKMARKS + YT_CARDS, 1936, 1168))
    assert texts == ["A made up crime series episode about a dud Some Channel", "Cutlets and the trolley problem: eating in silence"]


def test_the_youtube_guide_column_is_cut_by_its_named_anchors():
    texts = sorted(i.text_seen for i in blocks(YT_GUIDE + YT_CARDS, 1936, 1168))
    assert texts == ["A made up crime series episode about a dud Some Channel", "Cutlets and the trolley problem: eating in silence"]


def test_a_brand_with_a_capital_inside_stays_latin():
    assert merged("YouTube Premium", "УоиТиЬе Premium") == ["YouTube Premium"]
    assert merged("More from YouTube", "Моге from УоиТиЬе") == ["More from YouTube"]


@pytest.mark.parametrize("text", ["49k 9 hr ago", "1.2M views • 3 hrs ago", "12 min ago", "2 wks ago", "5 yrs ago"])
def test_short_forms_of_age_are_app_words(text):
    assert clean_line(text) == ""

