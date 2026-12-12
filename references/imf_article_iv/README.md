# IMF Article IV evidence - repatriation risk, revision 2 (17 September 2026)

What sits here: for each market, the passages of its most recent IMF Article IV staff report that
bear on the exchange system - Article VIII and XIV status, exchange restrictions, multiple currency
practices, FX access and transfers - each with the page it came from, extracted verbatim from the
published PDF. Nothing here is summarised or scored.

- `<ISO>.json` - `{iso, url, report_no, pages, hits: [{page, tag, text}]}`. `CEMAC.json` is the
  regional consultation, which is what covers its six members.
- `index.csv` - report number, date, page count, number of passages and the source URL per market.

The PDFs themselves are not kept in the repository: each file's `url` is the imf.org link it was
read from, and the report number identifies the document.

Coverage is 48 of 54 markets (47 national reports plus the CEMAC regional consultation). Not
retrieved: Burundi, Eritrea, Kenya, Mauritius, Namibia and Seychelles.

How it is used: `references/final/Repatriation_Risk_Africa_All_54_IMF_ArticleIV_final.xlsx` reads
these against the assessment's own Q1/Q2/Q3 definitions. Its "IMF Article IV review" sheet carries
the finding, the decision and the verbatim basis per market. The register scores from that
workbook - `backend/imports/repatriation_sheet.py` - so the evidence here is the provenance behind
dimension K.
