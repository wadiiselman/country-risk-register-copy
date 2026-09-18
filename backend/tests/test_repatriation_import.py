"""Importing the repatriation risk assessment's scores as dimension K."""
from pathlib import Path

import openpyxl
import pytest

from backend.imports.repatriation_sheet import FLOOR_MARKER, import_scores


def _workbook(path, rows):
    wb = openpyxl.Workbook()
    wb.active.title = "Read Me"
    wb["Read Me"]["A1"] = "Complete. Prepared 14 September 2026."
    bands = wb.create_sheet("Scoring Bands")
    bands.append(["Scoring Bands"]); bands.append([]); bands.append(["Raw Total", "Risk Score", "Label"])
    for raw, score, label in [(0, 5, "Very Low"), (1, 4, "Low"), (2, 3, "Moderate"), (3, 3, "Moderate"),
                              (4, 2, "High"), (5, 1, "Very High"), (6, 1, "Very High")]:
        bands.append([raw, score, label])
    ms = wb.create_sheet("Master Summary")
    ms.append(["Master Summary"]); ms.append(["note"]); ms.append([])
    ms.append(["Region", "Country", "Bloc", "Q1", "Q2", "Q3", "Raw Total", "Risk Score (1-5)", "Risk Label"])
    for r in rows:
        ms.append(r)
    wb.save(path)


def test_scores_are_written_once_with_the_prepared_date(seeded_db, tmp_path):
    path = tmp_path / "rep.xlsx"
    _workbook(path, [["East Africa", "Kenya", None, 1, 1, 1, 3, 3, "Moderate"],
                     ["Central Africa", "Congo, Dem. Rep.", None, 2, 1, 2, 5, 1, "Very High"],
                     ["East Africa", "Somalia", None, 1, "n/c", 1, 2, 3, "Moderate"]])
    result = import_scores(seeded_db, path)
    assert result["as_of"] == "2026-09-14"
    assert sorted(result["written"]) == ["COD", "KEN", "SOM"]
    assert result["floors"] == ["SOM"]
    rows = dict(seeded_db.execute(
        "SELECT country_code, value FROM analyst_assessments "
        "WHERE indicator_code = 'REPATRIATION_RISK_SCORE'").fetchall())
    assert rows == {"KEN": "3", "COD": "1", "SOM": "3"}
    just = seeded_db.execute("SELECT justification FROM analyst_assessments "
                             "WHERE country_code = 'SOM' AND indicator_code = 'REPATRIATION_RISK_SCORE'").fetchone()[0]
    assert just.startswith(FLOOR_MARKER)
    again = import_scores(seeded_db, path)
    assert again["written"] == [] and len(again["skipped"]) == 3


def test_a_score_that_disagrees_with_the_bands_is_refused(seeded_db, tmp_path):
    path = tmp_path / "rep.xlsx"
    _workbook(path, [["East Africa", "Kenya", None, 1, 1, 1, 3, 5, "Very Low"]])
    with pytest.raises(ValueError):
        import_scores(seeded_db, path)


def test_the_newest_revision_wins_and_the_original_is_the_fallback(tmp_path):
    """Which workbook the register reads is a written decision, not a folder sort."""
    from backend.imports.repatriation_sheet import _REVISIONS, newest_revision

    # Nothing there: the path is still nameable, and it is the oldest revision.
    assert newest_revision(tmp_path) == tmp_path / _REVISIONS[-1]

    # Only the original: it is used.
    (tmp_path / _REVISIONS[-1]).write_bytes(b"")
    assert newest_revision(tmp_path).name == Path(_REVISIONS[-1]).name

    # The revision exists too: it wins.
    newer = tmp_path / _REVISIONS[0]
    newer.parent.mkdir(parents=True, exist_ok=True)
    newer.write_bytes(b"")
    assert newest_revision(tmp_path) == newer
