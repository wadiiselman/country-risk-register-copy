"""Verifying the convertibility & transfer citations.

[user, 2026-12-12: Algeria's "Decree 25-304; practical transfer experience",
cited to Legal 500, "the source or the page was not found".]

The checks never change a citation, an answer or a score; they record what
each link does today and whether the page mentions what is cited.
"""
import pytest

from backend.source_verification import (
    citation_timestamp,
    classify,
    key_terms,
    robots_verdict,
    terms_found,
)


# ------------------------------------------------------------ claim terms
@pytest.mark.parametrize("claim,expected", [
    ("Decree 25-304; practical transfer experience", ["25-304"]),
    ("Reserves USD 616.3m, 2.5 months cover; RBM warning", ["616.3", "2.5", "rbm"]),
    ("USD 15.7bn FX sales; black market LYD 8.55", ["15.7", "lyd", "8.55"]),
    ("Exchange system, restrictions, MCPs, FX access and transfers", ["mcp"]),
    ("IGOC 2026 scope; MAD 2m facility", ["igoc"]),
    ("No restrictions; no statutory waiting periods", []),
])
def test_key_terms(claim, expected):
    assert key_terms(claim) == expected


def test_years_and_common_acronyms_prove_nothing():
    assert key_terms("IMF 2025 USD FX") == []


# ------------------------------------------------------------ matching
def test_all_some_none():
    assert terms_found("Decree n° 25–304 of 2025", ["25-304"]) == (["25-304"], "ALL")
    assert terms_found("RBM said 616.3 million", ["616.3", "2.5", "rbm"])[1] == "SOME"
    assert terms_found("nothing relevant", ["25-304"]) == ([], "NONE")
    assert terms_found("anything", []) == ([], "NO_TERMS")


def test_a_term_inside_a_longer_number_does_not_match():
    """'25-304' must not be found in '125-3041'."""
    assert terms_found("ref 125-3041", ["25-304"])[1] == "NONE"


def test_thousands_separators_on_the_page():
    assert terms_found("USD 1,234.5 million", ["1234.5"])[1] == "ALL"


def test_accents_and_case_fold():
    assert terms_found("La BCEAO a décidé", ["bceao"])[1] == "ALL"


# ------------------------------------------------------------ link status
@pytest.mark.parametrize("status,final,title,expected", [
    (200, "https://x.com/a/b", "Exchange controls", "OK"),
    (404, None, "", "MISSING"),
    (410, None, "", "MISSING"),
    (200, "https://x.com/a/b", "Page not found | Legal 500", "MISSING"),
    (200, "https://x.com/", "Home", "MISSING"),          # redirected to the home page
    (403, None, "", "BLOCKED"),
    (429, None, "", "BLOCKED"),
    (202, None, "", "UNREACHABLE"),
    (503, None, "", "UNREACHABLE"),
    (None, None, "", "UNREACHABLE"),
])
def test_classify(status, final, title, expected):
    assert classify(status, "https://x.com/a/b", final, title) == expected


# ------------------------------------------------------------ permission
URL = "https://example.com/report/page"


def test_no_robots_file_permits():
    assert robots_verdict(404, "", URL) == "PERMITTED"


def test_an_unreadable_robots_file_establishes_nothing():
    """imf.org answers robots.txt with 403: not permission."""
    assert robots_verdict(403, "", URL) == "UNKNOWN"
    assert robots_verdict(None, "", URL) == "UNKNOWN"


def test_disallowed_for_everyone():
    assert robots_verdict(200, "User-agent: *\nDisallow: /report/", URL) == "DISALLOWED"


def test_an_ai_crawler_opt_out_is_honoured_even_though_the_check_uses_a_browser_agent():
    """countryeconomy.com's case: allowed for *, disallowed for an AI crawler."""
    robots = "User-agent: *\nAllow: /\n\nUser-agent: ClaudeBot\nDisallow: /\n"
    assert robots_verdict(200, robots, URL) == "AI_DISALLOWED"


def test_permitted():
    assert robots_verdict(200, "User-agent: *\nDisallow:\n", URL) == "PERMITTED"


# ------------------------------------------------------------ archive date
@pytest.mark.parametrize("raw,expected", [
    ("22 Jul 2026", "20260722"), ("Sep 2026", "20260915"),
    ("February 2026", "20260215"), ("2026", "20260615")])
def test_citation_timestamp(raw, expected):
    assert citation_timestamp(raw) == expected


def test_seed_puts_the_check_on_the_health_panel(seeded_db):
    assert seeded_db.execute(
        "SELECT refresh_expected_days FROM data_sources WHERE code = 'SOURCE_LINK_CHECK'"
    ).fetchone() == (90,)


def test_latest_check_wins_per_citation(seeded_db):
    from backend.source_verification import latest_checks
    run = seeded_db.execute(
        "INSERT INTO ingestion_runs (source_code, status) VALUES ('SOURCE_LINK_CHECK', 'SUCCESS') "
        "RETURNING id").fetchone()[0]
    for when, status in (("2026-12-01T00:00:00Z", "OK"), ("2026-12-12T00:00:00Z", "MISSING")):
        seeded_db.execute(
            "INSERT INTO source_link_checks (ingestion_run_id, checked_at, url, supports, "
            "link_status, terms, terms_found) VALUES (?, ?, 'https://x/a', 'Decree 25-304', ?, "
            "'[\"25-304\"]', '[]')", (run, when, status))
    row = latest_checks(seeded_db)[("https://x/a", "Decree 25-304")]
    assert row["link_status"] == "MISSING"
    assert row["terms"] == ["25-304"]


def test_content_labels():
    from backend.source_verification import content_label
    assert content_label("SOME", ["616.3", "rbm"], ["rbm"]) == "1 of 2: rbm"
    assert content_label("NONE", ["25-304"], []) == "none of: 25-304"
    assert content_label(None, [], []) == "not read"


def _imf(report_no):
    return {"https://imf/x.pdf": {"report_no": report_no, "date": "Sep 2025", "pages": 99,
                                  "hits": [{"text": "the exchange system"}], "head": "",
                                  "file": "DZA.json"}}


def test_an_imf_citation_is_checked_by_report_number_not_by_descriptor_words():
    from backend.source_verification import check_citation
    c = {"url": "https://imf/x.pdf", "scope": "Algeria",
         "supports": "Exchange system, restrictions, MCPs, FX access and transfers",
         "source": "IMF Article IV staff report, IMF Country Report No. 25/270, September 2025"}
    row = check_citation(None, c, _imf("25/270"))
    assert (row["link_status"], row["content_status"], row["terms"]) == (
        "LOCAL_RECORD", "ALL", ["25/270"])


def test_a_citation_naming_a_different_report_is_flagged():
    from backend.source_verification import check_citation
    c = {"url": "https://imf/x.pdf", "scope": "Algeria", "supports": "x",
         "source": "IMF Country Report No. 24/111"}
    row = check_citation(None, c, _imf("25/270"))
    assert row["content_status"] == "NONE"
    assert "DIFFERENT report" in row["note"]
