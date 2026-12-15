"""The welcome screen plays once per tab and can never sit on top of the page."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frontend"))
import welcome  # noqa: E402


class _Slot:
    def __init__(self, st): self.st = st
    def html(self, body): self.st.sent.append(body)


class _St:
    def __init__(self): self.session_state, self.sent, self.slots = {}, [], 0
    def empty(self):
        self.slots += 1
        return _Slot(self)


def test_shown_once_then_never_again_in_the_same_tab(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(welcome.time, "time", lambda: clock[0])
    st = _St()
    welcome.show(st, ["EGY", "TUN"])
    clock[0] += 1                       # a rerun while it plays sends the SAME
    welcome.show(st, ["EGY", "TUN"])    # overlay, so the browser keeps it going
    assert len(st.sent) == 2 and st.sent[0] == st.sent[1]
    clock[0] += 60
    welcome.show(st, ["EGY", "TUN"])
    assert len(st.sent) == 2
    assert st.slots == 3                # the slot is there on every run


def test_the_overlay_is_hidden_at_both_ends_of_its_exit():
    # "to{visibility:hidden}" alone ends a rounding error short of 100% and
    # leaves an invisible layer that swallows every click.
    assert "@keyframes wl-gone{0%,100%{visibility:hidden}}" in welcome.build(["EGY"])


def test_no_inline_svg_which_streamlit_would_strip():
    assert "<svg" not in welcome.build(["EGY"])


def test_the_logo_file_is_there_and_transparent():
    from PIL import Image
    image = Image.open(welcome.LOGO)
    assert image.mode == "RGBA" and image.getpixel((0, 0))[3] == 0


def test_an_unknown_market_is_skipped():
    assert welcome.build(["EGY", "XXX"]) == welcome.build(["EGY"])
