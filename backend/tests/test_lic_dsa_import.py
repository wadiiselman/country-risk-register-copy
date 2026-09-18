"""The IMF 'List of LIC DSAs for PRGT-Eligible Countries', parsed and imported."""
import datetime

from backend.imports.lic_dsa import import_rows, parse_list

SAMPLE = """Count Country Latest publication
date
Risk of external
debt distress 1/
3 Benin 7/14/2025 Moderate Yes
8 Cameroon 4/ 3/24/2025 High Sustainable Yes
13 Congo, Democratic Republic of 7/16/2025 Moderate Yes
14 Congo, Republic of 4/ 3/24/2025 In debt distress 5/ Sustainable Yes
15 Côte d'Ivoire 2/11/2026 Moderate Yes
16 Djibouti 9/22/2025 In debt distress Unsustainable Yes
18 Eritrea
20 Gambia, The 12/23/2025 High Sustainable Yes
26 Honduras 12/10/2024 Low Yes
49 São Tomé and Príncipe  12/23/2025 In debt distress 5/ Sustainable Yes
68 Zimbabwe 4/ 10/2/2025 In debt distress Unsustainable Yes
1/ As of March 31, 2026 and based on the most recently published data, 9 countries are in debt distress
As of March 31, 2026
"""

REGISTER = {"BEN": "Benin", "CMR": "Cameroon", "COD": "DR Congo", "COG": "Congo, Rep.",
            "CIV": "Côte d'Ivoire", "DJI": "Djibouti", "ERI": "Eritrea", "GMB": "Gambia",
            "STP": "Sao Tome and Principe", "ZWE": "Zimbabwe", "KEN": "Kenya"}


def test_the_list_date_and_every_row_are_read():
    parsed = parse_list(SAMPLE)
    assert parsed["as_of"] == datetime.date(2026, 3, 31)
    rows = {r["name"]: r for r in parsed["rows"]}
    assert rows["Djibouti"]["risk"] == "In debt distress"
    assert rows["Djibouti"]["published"] == datetime.date(2025, 9, 22)
    assert rows["Djibouti"]["assessment"] == "Unsustainable"
    # footnote markers ("4/", "5/") are not dates or words
    assert rows["Cameroon"]["published"] == datetime.date(2025, 3, 24)
    assert rows["Congo, Republic of"]["risk"] == "In debt distress"
    assert rows["Congo, Republic of"]["assessment"] == "Sustainable"
    assert rows["Benin"]["assessment"] is None
    assert rows["Honduras"]["risk"] == "Low"
    assert "Eritrea" in parsed["without_dsa"]


def test_register_matching_handles_the_imf_spellings():
    parsed = parse_list(SAMPLE)
    from backend.imports.lic_dsa import match_register
    matched, unmatched = match_register(parsed["rows"], REGISTER)
    assert {m["iso"] for m in matched} == {"BEN", "CMR", "COD", "COG", "CIV", "DJI", "GMB", "STP", "ZWE"}
    assert unmatched == ["Honduras"]                 # not an African register market


def test_import_writes_cited_entries_once(seeded_db):
    parsed = parse_list(SAMPLE)
    first = import_rows(seeded_db, parsed, source_name="IMF_LIC_DSA_list_2026-03-31.pdf")
    assert "DJI" in first["written"] and "ERI" in first["no_dsa"]
    row = seeded_db.execute(
        "SELECT value, as_of_date, justification FROM analyst_assessments "
        "WHERE country_code = 'DJI' AND indicator_code = 'LIC_DSA_RISK'").fetchone()
    assert row[0] == "In debt distress"
    assert row[1] == "2025-09-22"
    assert "31 March 2026" in row[2] and "Unsustainable" in row[2]
    again = import_rows(seeded_db, parsed, source_name="IMF_LIC_DSA_list_2026-03-31.pdf")
    assert again["written"] == []
