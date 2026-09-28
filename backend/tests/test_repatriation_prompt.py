"""The re-check prompt must carry the market's own evidence, and invent nothing.

[user] "the prompt should include the exact source used in the sheet ... do not
invent sources, use the ones in the repatriation sheet". These pin that: every
source in, nothing else, and where the assessment names no monetary authority the
prompt says to identify one rather than naming an institution nobody cited.
"""
from backend.repatriation_prompt import authority_line, build_prompt

ASSESSMENT = {
    "bloc": "UEMOA / XOF",
    "evidence_vintage": "Dec 2025 - Sep 2026",
    "imf_report": "IMF Country Report No. 23/435, December 2023",
    "basis": "Matches the UEMOA baseline.",
}
CURRENT = {"q1": "1", "q2": "0", "q3": "1"}
RESULT = {"total": 2, "score": 3.0, "floor": False}
SOURCES = [
    {"source": "IMF Article IV staff report", "source_date": "December 2023",
     "supports": "Exchange system", "url": "https://www.imf.org/x", "is_bloc": False,
     "scope": "Senegal"},
    {"source": "BCEAO", "source_date": "2026", "supports": "Transfer rules",
     "url": "https://www.bceao.int/y", "is_bloc": True, "scope": "UEMOA bloc"},
]


def test_every_source_appears_with_its_date_and_url():
    text = build_prompt("Senegal", ASSESSMENT, CURRENT, RESULT, SOURCES)
    for source in SOURCES:
        assert source["source"] in text
        assert source["source_date"] in text
        assert source["url"] in text


def test_the_market_its_scores_and_its_vintage_are_all_stated():
    text = build_prompt("Senegal", ASSESSMENT, CURRENT, RESULT, SOURCES)
    assert "Senegal" in text
    assert "Raw total 2 of 6" in text and "3 of 5" in text
    assert ASSESSMENT["evidence_vintage"] in text
    assert ASSESSMENT["imf_report"] in text
    assert ASSESSMENT["bloc"] in text


def test_the_three_permitted_answers_are_spelled_out():
    text = build_prompt("Senegal", ASSESSMENT, CURRENT, RESULT, SOURCES)
    assert "A. NO CHANGE" in text
    assert "B. A NEWER DOCUMENT EXISTS THAT YOU CANNOT OPEN" in text
    assert "ask me to upload the PDF" in text
    assert "C. REVISED SCORES" in text


def test_a_named_authority_is_the_one_the_assessment_cites():
    line = authority_line("Senegal", SOURCES)
    assert "BCEAO" in line
    assert "identify the institution" not in line


def test_with_no_authority_cited_it_asks_rather_than_names_one():
    line = authority_line("Angola", [{"source": "U.S. State Dept ICS"}])
    assert "identify the institution first" in line
    # Nothing that looks like an invented institution name.
    assert "Banco" not in line and "Bank of" not in line


def test_a_floor_is_declared_in_the_prompt():
    text = build_prompt("Malawi", ASSESSMENT, {"q1": "1", "q2": "n/c", "q3": "1"},
                        {"total": 2, "score": 3.0, "floor": True}, SOURCES)
    assert "FLOOR" in text
    assert "n/c - not confirmed" in text


def test_a_market_with_no_assessment_still_produces_a_usable_prompt():
    text = build_prompt("Somalia", None, {"q1": None, "q2": None, "q3": None},
                        {"total": 0, "score": None, "floor": True}, [])
    assert "Somalia" in text
    assert "the assessment cites no source for this market" in text
    assert "- of 5" in text          # no score claimed


def test_the_scoring_direction_is_stated_so_it_cannot_be_read_backwards():
    text = build_prompt("Senegal", ASSESSMENT, CURRENT, RESULT, SOURCES)
    assert "0 is the best answer and 2 the worst" in text
    assert "lower is better" in text
