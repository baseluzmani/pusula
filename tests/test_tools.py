"""
Tools: the registry, the YouTube link parser, the transcript files and the
fetch script. No network: the fetch is replaced by a stub.

    python -m pytest tests/test_tools.py -q
"""
import os
import time

import pytest

from core import tools
from core import transcripts as tr

VID = "dQw4w9WgXcQ"


# --- registry ------------------------------------------------------------------

def test_registry_is_sound():
    assert tools.problems() == []
    assert tools.labels() == ["Portfolio brief", "YouTube transcript",
                              "PDF to text"]
    assert tools.by_label("YouTube transcript").id == "youtube_transcript"
    assert tools.by_id("nope") is None


def test_argv_builds_the_command_line():
    t = tools.Tool(
        id="demo", label="Demo", summary="", script="scripts/demo.py",
        fields=(tools.Field("links", "Links", "lines", positional=True),
                tools.Field("symbol", "Symbol"),
                tools.Field("keep_days", "Days", "number", 7),
                tools.Field("apply", "Apply", "flag"),
                tools.Field("tags", "Tags", "lines"),
                tools.Field("mode", "Mode", "choice", "a",
                            options=("a", "b"))))
    got = tools.argv(t, {"links": "x\ny, z", "symbol": "  SEMI.L ",
                         "apply": ["on"], "tags": "p q"})
    assert got == ["scripts/demo.py", "x", "y", "z", "--symbol", "SEMI.L",
                   "--keep-days", "7", "--apply", "--tags", "p",
                   "--tags", "q", "--mode", "a"]
    # empty text is skipped, an unticked flag is left out
    got = tools.argv(t, {"links": "", "symbol": "", "apply": [],
                         "keep_days": None, "mode": "b"})
    assert got == ["scripts/demo.py", "--mode", "b"]


def test_youtube_tool_argv():
    t = tools.by_id("youtube_transcript")
    assert tools.argv(t, {"links": f"https://youtu.be/{VID}"}) == [
        "scripts/youtube_transcript.py", f"https://youtu.be/{VID}",
        "--languages", "en, tr"]


# --- links -------------------------------------------------------------------

@pytest.mark.parametrize("link", [
    VID,
    f"https://www.youtube.com/watch?v={VID}",
    f"https://www.youtube.com/watch?v={VID}&t=42s&list=PL123",
    f"youtube.com/watch?feature=share&v={VID}",
    f"https://m.youtube.com/watch?v={VID}",
    f"https://music.youtube.com/watch?v={VID}",
    f"https://youtu.be/{VID}",
    f"https://youtu.be/{VID}?si=AbCdEf123",
    f"https://www.youtube.com/shorts/{VID}",
    f"https://www.youtube.com/live/{VID}?feature=share",
    f"https://www.youtube.com/embed/{VID}",
    f"  https://youtu.be/{VID}  ",
])
def test_video_id_formats(link):
    assert tr.video_id(link) == VID


@pytest.mark.parametrize("link", [
    "", "hello", "https://example.com/watch?v=" + VID,
    "https://www.youtube.com/@somechannel", "https://youtu.be/",
    "https://www.youtube.com/watch?v=short", "../../etc/passwd",
])
def test_video_id_rejects(link):
    with pytest.raises(ValueError):
        tr.video_id(link)


def test_parse_links_mixed_text():
    other = "abcdefghijk"
    ids, bad = tr.parse_links(
        f"https://youtu.be/{VID}\n\nnot-a-link, https://www.youtube.com/"
        f"watch?v={other} {VID}")
    assert ids == [VID, other]          # order kept, repeat dropped
    assert bad == ["not-a-link"]


def test_languages_and_tokens():
    assert tr.languages("EN, tr") == ["en", "tr"]
    assert tr.languages("") == ["en", "tr"]
    assert tr.tokens(30000) == 39900
    assert tr.tokens(None) == 0


# --- files -------------------------------------------------------------------

def test_save_list_load_delete(tmp_path):
    a, b = "aaaaaaaaaaa", "bbbbbbbbbbb"
    m = tr.save(a, "one two three", {"title": "First"}, tmp_path)
    assert m["words"] == 3 and m["tokens"] == 4
    time.sleep(1.1)                     # saved_at has 1s resolution
    tr.save(b, "four five", {"title": "Second"}, tmp_path)
    assert [r["id"] for r in tr.saved(tmp_path)] == [b, a]
    assert tr.load_text(a, tmp_path) == "one two three"
    assert tr.details(a, tmp_path)["url"].endswith(a)
    assert tr.exists(a, tmp_path)
    assert tr.delete(a, tmp_path)
    assert not tr.exists(a, tmp_path)
    assert not (tmp_path / f"{a}.json").exists()
    assert tr.load_text(a, tmp_path) is None
    assert [r["id"] for r in tr.saved(tmp_path)] == [b]


def test_details_survive_a_missing_json(tmp_path):
    tr.save(VID, "a b c d", None, tmp_path)
    (tmp_path / f"{VID}.json").unlink()
    d = tr.details(VID, tmp_path)
    assert d["words"] == 4 and d["title"] is None and d["saved_at"]


def test_bad_ids_never_touch_the_disk(tmp_path):
    assert tr.load_text("../../x", tmp_path) is None
    assert tr.details("../../x", tmp_path) is None
    assert tr.delete("../../x", tmp_path) is False
    with pytest.raises(ValueError):
        tr.save("../../x", "text", None, tmp_path)


def test_saved_ignores_other_files_and_missing_folder(tmp_path):
    assert tr.saved(tmp_path / "nothing-here") == []
    (tmp_path / "notes.txt").write_text("x")
    assert tr.saved(tmp_path) == []


def test_purge_keeps_recent(tmp_path):
    old, new = "ooooooooooo", "nnnnnnnnnnn"
    tr.save(old, "x", None, tmp_path)
    tr.save(new, "y", None, tmp_path)
    eight_days = time.time() - 8 * 86400
    os.utime(tmp_path / f"{old}.txt", (eight_days, eight_days))
    assert tr.purge(7, tmp_path) == [old]
    assert [r["id"] for r in tr.saved(tmp_path)] == [new]
    assert tr.purge(7, tmp_path / "missing") == []


def test_explain_gives_one_line():
    class TranscriptsDisabled(Exception):
        pass

    class Odd(Exception):
        pass

    assert "turned off" in tr.explain(TranscriptsDisabled("long\ntext"))
    assert tr.explain(Odd("first line\nsecond")) == "first line"
    assert tr.explain(Odd()) == "Odd"


# --- the script --------------------------------------------------------------

@pytest.fixture
def script(tmp_path, monkeypatch):
    import scripts.youtube_transcript as mod
    monkeypatch.setattr(tr.config, "TRANSCRIPTS_DIR", tmp_path)
    monkeypatch.setattr(tr, "keep_days", lambda: 7)
    monkeypatch.setattr(tr, "title", lambda vid: f"Title {vid}")
    return mod


def test_script_saves_and_finishes_ok(script, tmp_path, monkeypatch,
                                      capsys):
    monkeypatch.setattr(tr, "fetch", lambda vid, langs: {
        "text": "hello   there\nworld", "language": langs[0], "auto": True})
    assert script.main([f"https://youtu.be/{VID}", "--languages",
                        "tr,en"]) == 0
    out = capsys.readouterr().out
    assert "saved 3 words" in out and "tr auto captions" in out
    assert out.strip().splitlines()[-1] == "== finished ok"
    assert tr.load_text(VID, tmp_path) == "hello   there\nworld"
    assert tr.details(VID, tmp_path)["title"] == f"Title {VID}"


def test_script_one_failure_marks_the_run_failed(script, tmp_path,
                                                 monkeypatch, capsys):
    good = "ggggggggggg"

    class NoTranscriptFound(Exception):
        pass

    def fake(vid, langs):
        if vid == VID:
            raise NoTranscriptFound("x\ny")
        return {"text": "fine", "language": "en", "auto": False}

    monkeypatch.setattr(tr, "fetch", fake)
    assert script.main([VID, good, "junk"]) == 1
    out = capsys.readouterr().out
    assert "skipped, not a YouTube link: junk" in out
    assert f"{VID}: failed - no transcript" in out
    assert out.strip().splitlines()[-1] == "== finished failed"
    assert tr.exists(good, tmp_path) and not tr.exists(VID, tmp_path)


def test_fetch_joins_snippets(monkeypatch):
    """fetch() against a stand-in for the library's FetchedTranscript."""
    import youtube_transcript_api as yta

    class Snip:
        def __init__(self, text):
            self.text = text

    class Got(list):
        language_code = "en"
        is_generated = True

    class Api:
        def fetch(self, vid, languages):
            assert languages == ["en"]
            return Got([Snip("one\ntwo"), Snip("  "), Snip("three  four")])

    monkeypatch.setattr(yta, "YouTubeTranscriptApi", Api)
    got = tr.fetch(VID, ["en"])
    assert got == {"text": "one two three four", "language": "en",
                   "auto": True}
