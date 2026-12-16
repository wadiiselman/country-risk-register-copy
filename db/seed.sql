-- Seed Fixtures for Country Risk Register
--
-- Runs against db/schema.sql (SQLite). This file was written for Postgres
-- and moved here UNMODIFIED during the SQLite migration - every construct
-- it uses (multi-row VALUES, ON CONFLICT ... DO UPDATE SET ... EXCLUDED,
-- expression conflict targets matching methodology_indicator_bands_unique_band,
-- true/false literals, ISO date strings) is valid in both dialects. It is
-- dialect-neutral by accident, not by design; keep it that way if you edit it.
--
-- Apply with db/bootstrap.py, which is idempotent: re-running it re-applies
-- this file, and the ON CONFLICT split below is what makes that safe.

-- 1. Insert Countries
-- The real 27-market register (SPEC.md §10), read directly from
-- references/Register30_Country_Risk_v3.xlsx ("Country Scores" tab) via
-- generate_register_seed.py, not hand-typed. ISO codes converted from the
-- workbook's 2-letter codes to the 3-letter codes this schema and the
-- World Bank ingestor require, via the standard ISO 3166-1 table (e.g.
-- DZ->DZA, CI->CIV, CD->COD) - not invented. Region is the workbook's
-- "Region / currency zone" column verbatim. Togo's region is blank in the
-- workbook (a known gap, SPEC.md §10) - seeded as an explicit placeholder
-- rather than inferred, per instruction.
--
-- ON CONFLICT DO UPDATE, not DO NOTHING: country identity (name/region)
-- should self-correct on reseed, unlike the officer-entered snapshots
-- below where DO NOTHING preserves any subsequent manual edits. ZAF
-- already existed (was the old test fixture's South Africa) and is
-- corrected in place rather than duplicated; the old USA/GBR/COL test
-- rows are removed by 20260801000000_register_27_countries.sql.
INSERT INTO countries (iso_code, name, region) VALUES
('DZA', 'Algeria', 'North Africa / DZD'),
-- The register covers ALL 54 African sovereign states from 2026-09-10.
-- The first 28 were the risk function's own investable list; the rest were
-- added so coverage is a property of the data rather than of the list, and
-- so a market entering scope needs no code change. Many of the new ones are
-- thinly covered by the sources - that is real information and is reported
-- on the All Countries page rather than hidden.
('BDI', 'Burundi', 'East Africa / BIF'),
('CPV', 'Cabo Verde', 'West Africa / CVE'),
('CAF', 'Central African Republic', 'CEMAC / XAF'),
('TCD', 'Chad', 'CEMAC / XAF'),
('COM', 'Comoros', 'East Africa / KMF'),
('COG', 'Congo, Rep.', 'CEMAC / XAF'),
('DJI', 'Djibouti', 'East Africa / DJF'),
('GNQ', 'Equatorial Guinea', 'CEMAC / XAF'),
('ERI', 'Eritrea', 'East Africa / ERN'),
('SWZ', 'Eswatini', 'Southern Africa / SZL'),
('GAB', 'Gabon', 'CEMAC / XAF'),
('GMB', 'Gambia', 'West Africa / GMD'),
('GIN', 'Guinea', 'West Africa / GNF'),
('GNB', 'Guinea-Bissau', 'WAEMU / XOF'),
('LSO', 'Lesotho', 'Southern Africa / LSL'),
('LBR', 'Liberia', 'West Africa / LRD'),
('LBY', 'Libya', 'North Africa / LYD'),
('MWI', 'Malawi', 'Southern Africa / MWK'),
('MRT', 'Mauritania', 'North Africa / MRU'),
('NER', 'Niger', 'WAEMU / XOF'),
('STP', 'Sao Tome and Principe', 'West Africa / STN'),
('SYC', 'Seychelles', 'East Africa / SCR'),
('SLE', 'Sierra Leone', 'West Africa / SLE'),
('SOM', 'Somalia', 'East Africa / SOS'),
('SSD', 'South Sudan', 'East Africa / SSP'),
('SDN', 'Sudan', 'North Africa / SDG'),
-- AGO added 2026-09-09. Its currency is the kwanza; Frankfurter v2 carries
-- AOA daily from 1999, and Oxford, the IMF and the World Bank all cover it.
('AGO', 'Angola', 'Southern Africa / AOA'),
('BEN', 'Benin', 'WAEMU / XOF'),
('BWA', 'Botswana', 'Southern Africa / BWP'),
('BFA', 'Burkina Faso', 'WAEMU / XOF'),
('CMR', 'Cameroon', 'CEMAC / XAF'),
('CIV', 'Côte d''Ivoire', 'WAEMU / XOF'),
('COD', 'DR Congo', 'Central Africa / CDF'),
('EGY', 'Egypt', 'North Africa / EGP'),
('ETH', 'Ethiopia', 'East Africa / ETB'),
('GHA', 'Ghana', 'West Africa / GHS'),
('KEN', 'Kenya', 'East Africa / KES'),
('MDG', 'Madagascar', 'Southern Africa / MGA'),
('MLI', 'Mali', 'WAEMU / XOF'),
('MUS', 'Mauritius', 'Holding hub / MUR'),
('MAR', 'Morocco', 'North Africa / MAD'),
('MOZ', 'Mozambique', 'Southern Africa / MZN'),
('NAM', 'Namibia', 'Southern Africa / NAD'),
('NGA', 'Nigeria', 'West Africa / NGN'),
('RWA', 'Rwanda', 'East Africa / RWF'),
('SEN', 'Senegal', 'WAEMU / XOF'),
('ZAF', 'South Africa', 'Southern Africa / ZAR'),
('TZA', 'Tanzania', 'East Africa / TZS'),
('TGO', 'Togo', 'Unknown - see SPEC.md section 10'),
('TUN', 'Tunisia', 'North Africa / TND'),
('UGA', 'Uganda', 'East Africa / UGX'),
('ZMB', 'Zambia', 'Southern Africa / ZMW'),
('ZWE', 'Zimbabwe', 'Southern Africa / ZWG')
ON CONFLICT (iso_code) DO UPDATE SET name = EXCLUDED.name, region = EXCLUDED.region;

-- Pooled reserves [2026-09-11], SPEC section 5. WAEMU members hold their
-- reserves at the BCEAO, CEMAC members at the BEAC. SPEC names six WAEMU
-- states and Cameroon from the original 28; the 54-market register adds
-- Guinea-Bissau and Niger (WAEMU) and the other five CEMAC members.
-- Oxford and FRED each still publish a "national" ratio for these, and on
-- 2024 data they disagreed by up to 7 months (Central African Republic:
-- 9.59 against 2.28) - two different ways of inventing a national figure.
UPDATE countries SET reserves_pool = 'BCEAO'
 WHERE iso_code IN ('BEN', 'BFA', 'CIV', 'GNB', 'MLI', 'NER', 'SEN', 'TGO');
UPDATE countries SET reserves_pool = 'BEAC'
 WHERE iso_code IN ('CMR', 'CAF', 'TCD', 'COG', 'GNQ', 'GAB');

-- 2. Insert Data Sources
-- WORLD_BANK_WGI is a separate source id (3) from WORLD_BANK's default (2) -
-- see section 3/4 below for why these stay separate from REGULATORY_RISK.
INSERT INTO data_sources (code, name, base_url) VALUES
('WORLD_BANK', 'World Bank API', 'https://api.worldbank.org/v2'),
('OXFORD_ECONOMICS', 'Oxford Economics API', 'https://services.oxfordeconomics.com'),
('WORLD_BANK_WGI', 'World Bank WGI (Worldwide Governance Indicators)', 'https://api.worldbank.org/v2'),
-- TRADING_ECONOMICS feeds sovereign_rating_observations, not
-- quantitative_observations, and has no source_indicator_mappings row: it
-- supplies agency ratings (a category), not a measured indicator value.
-- It publishes S&P and Moody's only - NO Fitch - so every SPEC §3 selection
-- derived from it is incomplete and is flagged as such. See SPEC.md §3.
('TRADING_ECONOMICS', 'TradingEconomics sovereign credit ratings (S&P, Moody''s)', 'https://tradingeconomics.com'),
-- THEGLOBALECONOMY feeds sovereign_rating_observations like the row above,
-- and is the only source here carrying FITCH - the third agency SPEC.md §3
-- requires. 38 of the 54 markets have a table, 26 with Fitch, with history
-- back to the 1990s. Ratings are month-precision ("5/2026"), stored as the
-- first of the month. Scraped under the same terms as TradingEconomics:
-- robots.txt allows it, the pages are server-rendered, use is local.
-- DISCONTINUED 2026-12-12: every /credit_rating/ page, and the index, answers
-- HTTP 410 Gone ("permanently removed ... it will not be coming back"). The
-- ingestor was removed; this row stays because the 5,046 ratings it
-- collected still reference it, and the audit trail records what ran.
('THEGLOBALECONOMY', 'TheGlobalEconomy sovereign credit ratings (S&P, Moody''s, Fitch)', 'https://www.theglobaleconomy.com'),
-- WIKIPEDIA [2026-12-12] replaces THEGLOBALECONOMY as the feed of Fitch and
-- Moody's: "List of countries by credit rating" through the MediaWiki API,
-- which permits automated access. Every row is dated and cited (Fitch rows to
-- Fitch's own press releases). Anyone can edit it, so the ingestor refuses
-- undated and off-scale ratings and HOLDS an implausible jump for review -
-- backend/ingestion/wikipedia_ratings.py. CC BY-SA 4.0, credited on screen.
('WIKIPEDIA', 'Wikipedia - List of countries by credit rating (CC BY-SA 4.0)', 'https://en.wikipedia.org/wiki/List_of_countries_by_credit_rating'),
-- SOURCE_LINK_CHECK [2026-12-12] is not a data source: it is the periodic check
-- that the convertibility & transfer citations still exist and still say what
-- is cited (backend/source_verification.py). A row here puts it on the audit
-- page's Source health panel, so a check nobody has run for a quarter shows.
('SOURCE_LINK_CHECK', 'Convertibility & transfer sources - link and content check', NULL),
-- IMF_IL is the International Liquidity dataflow of the IMF SDMX 3.0 API -
-- the IFS reserves section. Chosen over IRFCL, which was tried first and
-- rejected: IRFCL is the SDDS reserve-template and only 7 of this
-- register's 27 markets submit it (Tunisia, Nigeria, Kenya and Ghana all
-- absent). IL covers 20. Free, no key, no registration.
('IMF_IL', 'IMF International Liquidity (SDMX 3.0, IFS reserves section)', 'https://api.imf.org/external/sdmx/3.0'),
-- IMF_ER is the Exchange Rates dataflow of the same API. PRIMARY for FX,
-- because it covers all 27 markets; Frankfurter covers 1 of the 22
-- currencies they use (ZAR), being a wrapper over ECB reference rates which
-- list only majors. That coverage fact, not a preference, sets the priority.
('IMF_ER', 'IMF Exchange Rates (SDMX 3.0)', 'https://api.imf.org/external/sdmx/3.0'),
-- FRANKFURTER is ECB reference rates. Kept as a FALLBACK and an independent
-- corroboration for the one currency it carries: different provenance from
-- the IMF, so agreement between them is meaningful.
('FRANKFURTER', 'Frankfurter (ECB reference rates)', 'https://api.frankfurter.dev')
ON CONFLICT (code) DO NOTHING;

-- FRED [2026-09-10]. A REPUBLISHER, not an original compiler: it carries
-- series from the IMF, the World Bank and national statistical offices under
-- its own ids. It is here for two reasons - a third opinion on Tunisia's
-- reserves, and a months-of-cover figure for Senegal on a basis Oxford does
-- not publish.
--
-- It is unlike every other source here in one way that shapes the seed
-- below: a FRED series id encodes the COUNTRY and the indicator together
-- (SENBRASSMIMH, TUNFAFARUSD). There is no "this indicator, all countries"
-- request, so the country->series map lives in source_params and adding a
-- country is an edit there.
INSERT INTO data_sources (code, name, base_url) VALUES
('FRED', 'FRED (Federal Reserve Bank of St. Louis)', 'https://api.stlouisfed.org/fred')
ON CONFLICT (code) DO NOTHING;

-- TRADING_ECONOMICS_MACRO [2026-09-11]: reserves and imports scraped from
-- TradingEconomics, DISPLAY ONLY by decision. A separate code from the
-- ratings scraper's TRADING_ECONOMICS so the two scrapers' runs stay
-- separate in ingestion_runs and on the audit page. Same scraping
-- permission as the ratings (see SPEC.md, 2026-09-07 exception).
INSERT INTO data_sources (code, name, base_url) VALUES
('TRADING_ECONOMICS_MACRO', 'TradingEconomics reserves & imports (scraped, display only)', 'https://tradingeconomics.com')
ON CONFLICT (code) DO NOTHING;

-- IMF_DATAMAPPER [2026-09-11]: the IMF's own ready-made months of import
-- cover (Reserves_M, "Reserve/(Import/12)", ARA dataset). Additional
-- information only, by decision: annual, nine register markets. A different
-- service from the SDMX 3.0 API that IMF_IL / IMF_ER use - the DataMapper
-- serves the ratios behind the imf.org charts, which SDMX does not carry.
INSERT INTO data_sources (code, name, base_url) VALUES
('IMF_DATAMAPPER', 'IMF DataMapper (ARA reserve adequacy ratios)', 'https://www.imf.org/external/datamapper/api/v1')
ON CONFLICT (code) DO NOTHING;

-- 3. Insert Indicator Definitions
-- SOVEREIGN_RISK added: SPEC.md §2/§3 dimension 1 (weakest agency rating),
-- previously missing entirely. RESERVES_MONTHS_IMPORT is SPEC §5's
-- reserves input. Display only: deliberately not in
-- methodology_indicator_configs (see section 6), the same SPEC §9
-- "supporting indicator" treatment as GDP_GROWTH/INFLATION.
--
-- [2026-09-08] It is now INGESTED, quarterly, from Oxford Economics
-- (see section 4) rather than transcribed. The 27 placeholder assessment
-- rows that stood in for it were deleted in section 9. The definition
-- stays here - the mapping's foreign key needs it.
INSERT INTO indicator_definitions (code, name, category) VALUES
('GDP_GROWTH', 'Real GDP Growth Rate (%)', 'Economic'),
('INFLATION', 'Consumer Price Inflation (%)', 'Economic'),
('TRANSFER_REPATRIATION', 'Transfer & Repatriation Risk (Qualitative)', 'Financial'),
('REGULATORY_RISK', 'Regulatory Risk Rating (Qualitative)', 'Political'),
('FX_CONVERTIBILITY_RISK', 'FX Convertibility Risk (Structured)', 'Financial'),
('EXPROPRIATION_RISK', 'Expropriation Risk (Structured)', 'Political'),
('SOVEREIGN_RISK', 'Sovereign Risk & Political Stability (Weakest Agency Rating)', 'Political'),
('RESERVES_MONTHS_IMPORT', 'FX Reserves (Months of Import Cover)', 'Financial'),
-- RESERVES_FX_USD [2026-09-09]: the NUMERATOR behind the months-of-cover
-- ratio, carried in its own right so the two sources can be compared
-- directly. Oxford publishes months of cover; the IMF publishes only the
-- stock of reserves, and reconstructing Oxford's ratio would need an
-- imports denominator whose formula Oxford itself varies by country
-- (3 x RES$/MG$ for Tunisia, 12 x Reserves/Imports for Nigeria). Comparing
-- the stock is like-for-like; comparing a ratio against a rebuilt ratio is
-- not. Display and cross-check only - no methodology_indicator_configs row.
('RESERVES_FX_USD', 'FX Reserves (US$ millions)', 'Financial'),
-- SOVEREIGN_RATING_CREDR [2026-09-09]: Oxford's "Credit rating, average"
-- (CREDR, units AAA=20) - the average of Moody's, S&P and Fitch on a
-- 20-point scale. Ingested as a cross-check on the agency ratings scraped
-- from TradingEconomics, and as a fallback for when that scraper fails:
-- Oxford is an API with a contract behind it, the scraper is a web page that
-- can change shape overnight.
--
-- NOT CREDR_EPRE. Oxford's glossary describes that one as a 1-10 rating
-- conversion, but the series this subscription returns is not that - it puts
-- Ethiopia, in selective default, at 6.0 of 10. See SPEC.md.
--
-- NOT SCORED TODAY, by instruction. SPEC.md section 3 takes the WEAKEST of
-- the three agencies; CREDR is their average, a different and systematically
-- more optimistic statement of the same risk.
('SOVEREIGN_RATING_CREDR', 'Sovereign Rating - Oxford average of the 3 agencies (AAA=20)', 'Political'),
-- Two more Oxford risk ratings [2026-09-10], display only.
--
-- THREE SCALES RUNNING IN DIFFERENT DIRECTIONS, none interchangeable:
--   FX_RISK_EPRE       1-10, 1 = LOWEST risk  (inverse of this register)
--   TRADE_CREDIT_RISK  0-7,  7 = LOWEST risk  (same direction, wider range)
--   this register      1-5,  5 = LOWEST risk
-- Each carries its range in its own name for that reason, and neither is
-- scored without an explicit band table.
--
-- TRADE_CREDIT_RISK is Coface's A1-D assessment translated by Oxford to
-- 0-7. It measures CORPORATE non-payment risk, which is a different
-- question from SOVEREIGN_RISK and not a substitute for it.
('FX_RISK_EPRE', 'Exchange Rate Risk - Oxford EPRE score (1-10, 1 = lowest risk)', 'Financial'),
('SOVEREIGN_RATING_EPRE', 'Sovereign Risk - Oxford EPRE score (1-10, 1 = lowest risk)', 'Political'),
('TRADE_CREDIT_RISK', 'Trade Credit Risk - Coface via Oxford (0-7, 7 = lowest risk)', 'Financial'),
-- FX_RATE_USD is the raw observation: units of domestic currency per US
-- dollar, end of period, monthly. FX_VOLATILITY is DERIVED from it by
-- backend/scoring/fx_volatility.py and is never ingested - storing a
-- computed number as if a source had published it is precisely what
-- SPEC.md forbids.
('FX_RATE_USD', 'Exchange Rate (domestic currency per USD, end of period)', 'Financial'),
('FX_VOLATILITY', 'FX Volatility (annualised stdev of monthly returns, %)', 'Financial'),
-- WGI ingestion (2026-08-04): World Bank retired the old percentile-rank
-- codes (RQ.PER.RNK etc.) in its 2025 methodology revision and replaced
-- them with absolute .SC governance scores (0-100, NOT a percentile - a
-- different scale despite the same numeric range). REGULATORY_QUALITY_WGI
-- is the same underlying dimension as REGULATORY_RISK but is deliberately
-- its own indicator_code, not a replacement value for REGULATORY_RISK:
-- REGULATORY_RISK's existing bands are keyed to qualitative WGI labels
-- ('Moderate', etc.), and an absolute score like 48.7 would silently match
-- the wrong thing if it ever shared that key (Tunisia would score 4 under
-- the old label bands vs. 2 in the actual register). RULE_OF_LAW_WGI and
-- POLITICAL_STABILITY_WGI are ingested as candidates/supporting context
-- pending the supervisor's decision on which best fits SPEC §3/§4. None of
-- the three have a methodology_indicator_configs row (see section 6) or any
-- methodology_indicator_bands rows (see section 7) - ingested and stored
-- only, they cannot enter any composite until that decision is made.
-- RESERVES_MONTHS_IMPORT_WDI [2026-09-17]: the series the Operating Reference
-- names - World Bank WDI FI.RES.TOTL.MO, "total reserves in months of
-- imports". DISPLAY ONLY. It has no methodology_indicator_configs row, so it
-- cannot score, and its own indicator_code keeps it out of the priority that
-- resolves RESERVES_MONTHS_IMPORT between Oxford and FRED.
--
-- It is a DIFFERENT MEASURE from Oxford's, not a second opinion: total
-- reserves INCLUDING gold and SDRs over imports of goods AND services,
-- against Oxford's foreign exchange over goods alone. Measured across the
-- register on 2026-09-17: of the 33 markets both publish, 21 land in a
-- different band - Ghana 1.64 against 6.93, Equatorial Guinea 0.01 against
-- 7.33. Its vintages are also older: ten predate 2023 and four are from the
-- 1990s, which is why the year is shown beside every figure and never
-- dropped.
('RESERVES_MONTHS_IMPORT_WDI', 'FX Reserves (Months of Import Cover, World Bank WDI)', 'Financial'),
('REGULATORY_QUALITY_WGI', 'Regulatory Quality - WGI Governance Score (0-100, absolute)', 'Political'),
('RULE_OF_LAW_WGI', 'Rule of Law - WGI Governance Score (0-100, absolute)', 'Political'),
('POLITICAL_STABILITY_WGI', 'Political Stability - WGI Governance Score (0-100, absolute)', 'Political'),
-- The other three WGI dimensions [2026-12-12, user]. The World Bank publishes six;
-- the register scored three. Shown on the Governance tab, NOT scored: adding them
-- to the composite moves every market and waits for the configuration panel.
('VOICE_ACCOUNTABILITY_WGI', 'Voice and Accountability - WGI Governance Score (0-100, absolute)', 'Political'),
('GOVERNMENT_EFFECTIVENESS_WGI', 'Government Effectiveness - WGI Governance Score (0-100, absolute)', 'Political'),
('CONTROL_OF_CORRUPTION_WGI', 'Control of Corruption - WGI Governance Score (0-100, absolute)', 'Political'),
-- How solid each WGI score is [2026-12-12]: the two ends of the World Bank's 90%
-- confidence interval, and the number of sources behind the estimate. Category
-- 'WGI detail' keeps them out of the dimension list. The World Bank calls a change
-- over time significant only when the two intervals do not overlap (WGI 2026
-- methodology, section 4), and a score resting on one or two sources is weaker
-- evidence than one resting on ten. Codes are <DIMENSION>_WGI_LB / _UB / _SOURCES.
('VOICE_ACCOUNTABILITY_WGI_LB', 'Voice and Accountability - WGI 90% interval, lower bound', 'WGI detail'),
('VOICE_ACCOUNTABILITY_WGI_UB', 'Voice and Accountability - WGI 90% interval, upper bound', 'WGI detail'),
('VOICE_ACCOUNTABILITY_WGI_SOURCES', 'Voice and Accountability - WGI number of sources', 'WGI detail'),
('POLITICAL_STABILITY_WGI_LB', 'Political Stability - WGI 90% interval, lower bound', 'WGI detail'),
('POLITICAL_STABILITY_WGI_UB', 'Political Stability - WGI 90% interval, upper bound', 'WGI detail'),
('POLITICAL_STABILITY_WGI_SOURCES', 'Political Stability - WGI number of sources', 'WGI detail'),
('GOVERNMENT_EFFECTIVENESS_WGI_LB', 'Government Effectiveness - WGI 90% interval, lower bound', 'WGI detail'),
('GOVERNMENT_EFFECTIVENESS_WGI_UB', 'Government Effectiveness - WGI 90% interval, upper bound', 'WGI detail'),
('GOVERNMENT_EFFECTIVENESS_WGI_SOURCES', 'Government Effectiveness - WGI number of sources', 'WGI detail'),
('REGULATORY_QUALITY_WGI_LB', 'Regulatory Quality - WGI 90% interval, lower bound', 'WGI detail'),
('REGULATORY_QUALITY_WGI_UB', 'Regulatory Quality - WGI 90% interval, upper bound', 'WGI detail'),
('REGULATORY_QUALITY_WGI_SOURCES', 'Regulatory Quality - WGI number of sources', 'WGI detail'),
('RULE_OF_LAW_WGI_LB', 'Rule of Law - WGI 90% interval, lower bound', 'WGI detail'),
('RULE_OF_LAW_WGI_UB', 'Rule of Law - WGI 90% interval, upper bound', 'WGI detail'),
('RULE_OF_LAW_WGI_SOURCES', 'Rule of Law - WGI number of sources', 'WGI detail'),
('CONTROL_OF_CORRUPTION_WGI_LB', 'Control of Corruption - WGI 90% interval, lower bound', 'WGI detail'),
('CONTROL_OF_CORRUPTION_WGI_UB', 'Control of Corruption - WGI 90% interval, upper bound', 'WGI detail'),
('CONTROL_OF_CORRUPTION_WGI_SOURCES', 'Control of Corruption - WGI number of sources', 'WGI detail'),
-- WGI_GOVERNANCE_SCORE [2026-09-17]: the one band table the Operating Reference
-- uses three times - political stability, regulatory quality and rule of law -
-- so there is one set of governance thresholds, not three. Applied to the
-- ABSOLUTE 0-100 score each of those three indicators already carries.
('WGI_GOVERNANCE_SCORE', 'WGI absolute governance score (0-100), banded for the Operating Reference', 'Political'),
-- FX_DEPRECIATION_3M [2026-09-17]: the worst rolling three-month depreciation
-- against the USD in the last 12 months, % of value lost. DERIVED at read
-- time from FX_RATE_USD (backend/scoring/depreciation.py), never stored -
-- this definition exists to carry its band table.
('FX_DEPRECIATION_3M', 'Worst rolling 3-month depreciation vs USD, last 12 months (% of value lost, derived)', 'Financial'),
('FX_DEPRECIATION_36M', 'Cumulative 36-month depreciation vs USD (% of value lost, derived)', 'Financial'),
-- Dimension K, convertibility and transfer [2026-09-17]. Recorded as TWO
-- judgements on the same written rubric plus one fact; K itself is derived
-- (backend/scoring/convertibility.py) - the weaker judgement, capped at 4
-- where entry registration is required. Stored in analyst_assessments, so
-- every entry is on the Change Log and can be undone like any other.
('CONVERTIBILITY_JUDGEMENT', 'Convertibility - ability to convert local currency into hard currency (rubric 1-5)', 'Financial'),
('TRANSFER_JUDGEMENT', 'Transfer - ability to transfer the proceeds out (rubric 1-5)', 'Financial'),
('ENTRY_REGISTRATION', 'Central bank registration at entry required as a precondition of repatriation (1 = yes, 0 = no)', 'Financial'),
-- The repatriation risk assessment [decision 2026-09-17]: its 1-5 Risk Score
-- stands for dimension K. Imported by backend/imports/repatriation_sheet.py
-- as analyst assessments, so it is on the Change Log and can be undone.
('REPATRIATION_RAW_TOTAL', 'Repatriation assessment raw total (0-6, lower is better) - converts to the convertibility & transfer score', 'Financial'),
('REPATRIATION_Q1', 'Repatriation Q1 - legal and regulatory framework (0-2, lower is better)', 'Financial'),
('REPATRIATION_Q2', 'Repatriation Q2 - practical accessibility (0-2, lower is better)', 'Financial'),
('REPATRIATION_Q3', 'Repatriation Q3 - recent direction (0-2, lower is better)', 'Financial'),
('REPATRIATION_RISK_SCORE', 'Repatriation risk score (1-5) from the repatriation risk assessment - used as convertibility & transfer', 'Financial'),
-- A named event overriding the computed trend (Operating Reference section 6):
-- value Improving / Stable / Deteriorating, the event in the justification,
-- the event date as the as-of date.
('TREND_OVERRIDE', 'Trend override for a named event (coup, new exchange control, sanctions lifted)', 'Political'),
-- IMF LIC-DSA risk of external debt distress [2026-09-17], imported from the IMF's
-- published list by backend/imports/lic_dsa.py. Operating Reference rule 2.
('LIC_DSA_RISK', 'IMF LIC-DSA risk of external debt distress (Low / Moderate / High / In debt distress)', 'Political')
ON CONFLICT (code) DO NOTHING;

-- FRED indicators [2026-09-10]. Separate codes, deliberately.
--
-- RESERVES_MONTHS_IMPORT_GS is NOT RESERVES_MONTHS_IMPORT under a different
-- source. FRED's series is "Net Reserves by Months of Imported Goods AND
-- SERVICES"; Oxford's RES$M is goods only. Services imports enlarge the
-- denominator, so FRED reads consistently lower - Tunisia 4.50 against
-- Oxford's 5.31 for 2024, Senegal 3.28 against 2.54, a 10-29% gap that is
-- not measurement error but a different question being answered.
--
-- Filing them as one indicator with two sources would let priority resolve
-- between them, and a country's ratio would then step whenever the winning
-- source changed - the same defect as splicing two FX feeds into one return
-- series. Two indicators, shown side by side with their bases named, cannot
-- do that.
--
-- Neither is scored: SPEC section 5's bands are calibrated on the goods
-- basis, and feeding a goods-and-services ratio into them would band every
-- country one step too harshly.
INSERT INTO indicator_definitions (code, name, category) VALUES
('RESERVES_MONTHS_IMPORT_GS', 'FX Reserves (Months of Import Cover, goods AND services basis)', 'Financial'),
-- The denominator, carried in its own right so a derived months-of-cover
-- figure can be shown with both of its inputs visible rather than as a bare
-- number nobody can check.
('IMPORTS_GS_USD', 'Imports of Goods and Services (US$ millions)', 'Economic')
ON CONFLICT (code) DO NOTHING;

-- TradingEconomics "as reported" indicators [2026-09-11]. The value is kept in
-- the market's own currency, scale and period - quantitative_observations
-- .unit/.frequency say which - and converted to US$ millions per month only
-- at read time (backend/scoring/te_cover.py), with the conversion shown.
--
-- Deliberately NOT RESERVES_FX_USD: a TND-thousands figure filed under an
-- indicator defined in US$ millions is a unit error waiting to happen, and a
-- separate code keeps these out of source priority - display only.
INSERT INTO indicator_definitions (code, name, category) VALUES
('RESERVES_FX_REPORTED', 'FX Reserves, as reported by TradingEconomics (own currency and scale)', 'Financial'),
('IMPORTS_GOODS_REPORTED', 'Imports of Goods, as reported by TradingEconomics (own currency, scale and period)', 'Economic')
ON CONFLICT (code) DO NOTHING;

-- The IMF's own ratio, its own code: never merged with Oxford's, whose
-- denominator formula differs by country, and never scored.
INSERT INTO indicator_definitions (code, name, category) VALUES
('RESERVES_MONTHS_IMPORT_IMF', 'FX Reserves, months of imports - IMF ARA ratio (annual)', 'Financial')
ON CONFLICT (code) DO NOTHING;

-- 4. Insert Source-Indicator Mappings
-- GDP Growth and Inflation will map to World Bank. The qualitative ones are analyst assessments.
-- WGI mappings use unit 'WGI_SCORE_0_100' rather than a bare '0-100', so
-- this scale is never mistaken for the retired percentile-rank convention.
--
-- OXFORD_ECONOMICS / RESERVES_MONTHS_IMPORT [2026-09-08]: live, replacing
-- the stub. Confirmed against the real API - a POST to
-- /api/download?includemetadata=true for RES$M returns
-- "Reserves, months of import cover", Units "Months", HasQuarterly true.
--
-- source_params carries the three request fields Oxford needs on top of
-- the variable code. They are source mnemonics, so they live HERE and not
-- in backend/ingestion/oxford_economics.py (SPEC.md: "No indicator
-- mnemonics, units, or band values hardcoded"). Changing databank or
-- product type is a seed edit, not a code change.
--
-- MONTHLY [2026-09-08, by instruction]. Asking monthly returns 26 of the 27
-- in a single call - more than quarterly did (13), because Oxford answers a
-- monthly request for every country whether or not it publishes the series
-- at that resolution.
--
-- BUT THE MONTHLY VALUES ARE UP-SAMPLED, NOT MEASURED MONTHLY. Oxford
-- repeats each period's figure across its months: Nigeria's 2024 monthly
-- series holds 4 distinct numbers (its quarterly values, each carried over
-- three months), Benin's holds 1 (its annual value over twelve). So monthly
-- buys uniform handling and full coverage, not extra information, and the
-- chart is a staircase. The UI says which resolution is really underneath,
-- inferred from the repetition - the API states it nowhere.
--
-- Still "ask for this first", not a guarantee: the ingestor re-asks
-- annually for anything a monthly request omits.
--
-- RegionCodeOverrides: Oxford's region code for a country where it differs
-- from the register's ISO code. DR Congo is the only one so far - Oxford
-- files it under ZAR, the retired Zaire code, and a request for COD returns
-- nothing with no error. (Their COG is Congo-Brazzaville, a DIFFERENT
-- country - the same trap TradingEconomics sets with its "congo" slug.)
-- Here rather than in Python because it is a source's own coding scheme,
-- exactly the kind of mnemonic SPEC.md keeps out of code.
--
-- RESERVES_FX_USD has TWO sources, which is what `priority` exists for
-- (lower wins). IMF is primary: Oxford's own metadata names the IMF as its
-- source for this series, so the IMF figure is the original and Oxford's is
-- a redistribution. Oxford is the fallback, and covers 6 countries the IMF
-- does not (the WAEMU states report through the BCEAO regionally, plus
-- Tanzania). Swapping primacy is an edit to these two numbers.
--
-- ValueScale normalises both to US$ MILLIONS, the stored unit: the IMF
-- returns raw USD (34,822,400,000) and Oxford returns millions (36,778.36).
-- Without it the two sources differ by a factor of a million and every
-- comparison is nonsense - the kind of silent scale error this register
-- exists to prevent. It lives here, not in Python, because it is a property
-- of the source feed.
INSERT INTO source_indicator_mappings (source_code, indicator_code, source_indicator_code, frequency, unit, source_params, priority) VALUES
('WORLD_BANK', 'GDP_GROWTH', 'NY.GDP.MKTP.KD.ZG', 'ANNUAL', '%', NULL, 100),
('WORLD_BANK', 'INFLATION', 'FP.CPI.TOTL.ZG', 'ANNUAL', '%', NULL, 100),
-- DateRange reaches back to 1990 for this series alone: several African
-- economies last reported reserve cover in the 1990s, and the default
-- 2020-2026 window would return nothing for them - which reads as "no
-- data" when the truth is "the latest figure is from 1994". A source's
-- staleness has to be visible, not filtered out.
('WORLD_BANK', 'RESERVES_MONTHS_IMPORT_WDI', 'FI.RES.TOTL.MO', 'ANNUAL', 'months',
 '{"DateRange": "1990:2026"}', 100),
('WORLD_BANK_WGI', 'REGULATORY_QUALITY_WGI', 'GOV_WGI_RQ.SC', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'RULE_OF_LAW_WGI', 'GOV_WGI_RL.SC', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'POLITICAL_STABILITY_WGI', 'GOV_WGI_PV.SC', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'VOICE_ACCOUNTABILITY_WGI', 'GOV_WGI_VA.SC', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'GOVERNMENT_EFFECTIVENESS_WGI', 'GOV_WGI_GE.SC', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'CONTROL_OF_CORRUPTION_WGI', 'GOV_WGI_CC.SC', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'VOICE_ACCOUNTABILITY_WGI_LB', 'GOV_WGI_VA.SC_LB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'VOICE_ACCOUNTABILITY_WGI_UB', 'GOV_WGI_VA.SC_UB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'VOICE_ACCOUNTABILITY_WGI_SOURCES', 'GOV_WGI_VA.SR', 'ANNUAL', 'count', NULL, 100),
('WORLD_BANK_WGI', 'POLITICAL_STABILITY_WGI_LB', 'GOV_WGI_PV.SC_LB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'POLITICAL_STABILITY_WGI_UB', 'GOV_WGI_PV.SC_UB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'POLITICAL_STABILITY_WGI_SOURCES', 'GOV_WGI_PV.SR', 'ANNUAL', 'count', NULL, 100),
('WORLD_BANK_WGI', 'GOVERNMENT_EFFECTIVENESS_WGI_LB', 'GOV_WGI_GE.SC_LB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'GOVERNMENT_EFFECTIVENESS_WGI_UB', 'GOV_WGI_GE.SC_UB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'GOVERNMENT_EFFECTIVENESS_WGI_SOURCES', 'GOV_WGI_GE.SR', 'ANNUAL', 'count', NULL, 100),
('WORLD_BANK_WGI', 'REGULATORY_QUALITY_WGI_LB', 'GOV_WGI_RQ.SC_LB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'REGULATORY_QUALITY_WGI_UB', 'GOV_WGI_RQ.SC_UB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'REGULATORY_QUALITY_WGI_SOURCES', 'GOV_WGI_RQ.SR', 'ANNUAL', 'count', NULL, 100),
('WORLD_BANK_WGI', 'RULE_OF_LAW_WGI_LB', 'GOV_WGI_RL.SC_LB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'RULE_OF_LAW_WGI_UB', 'GOV_WGI_RL.SC_UB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'RULE_OF_LAW_WGI_SOURCES', 'GOV_WGI_RL.SR', 'ANNUAL', 'count', NULL, 100),
('WORLD_BANK_WGI', 'CONTROL_OF_CORRUPTION_WGI_LB', 'GOV_WGI_CC.SC_LB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'CONTROL_OF_CORRUPTION_WGI_UB', 'GOV_WGI_CC.SC_UB', 'ANNUAL', 'WGI_SCORE_0_100', NULL, 100),
('WORLD_BANK_WGI', 'CONTROL_OF_CORRUPTION_WGI_SOURCES', 'GOV_WGI_CC.SR', 'ANNUAL', 'count', NULL, 100),
('OXFORD_ECONOMICS', 'RESERVES_MONTHS_IMPORT', 'RES$M', 'MONTHLY', 'Months',
 '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}}', 100),
('OXFORD_ECONOMICS', 'RESERVES_FX_USD', 'RES$', 'MONTHLY', 'USD_MN',
 '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}, "ValueScale": 1}', 20),
-- IL dimensions are COUNTRY.INDICATOR.UNIT.FREQUENCY; the ingestor asks for
-- every country at once with '*' in the country position. UNIT is a real
-- dimension here - the same series is published in USD, XDR and FTO, so
-- omitting it would mix three currencies into one column.
('IMF_IL', 'RESERVES_FX_USD', 'RXF11FX_REVS', 'MONTHLY', 'USD_MN',
 '{"Dataflow": "IL", "Agency": "IMF.STA", "Version": "+", "Unit": "USD", "Frequency": "M", "ValueScale": 0.000001}', 10),
-- ANNUAL, not monthly: Oxford publishes this one yearly, and asking monthly
-- would return the same figure repeated twelve times (the same up-sampling
-- described above for reserves).
-- FRANKFURTER IS PRIMARY (priority 10) and now covers the WHOLE register.
--
-- Its **v2** API tracks 86 central banks and 201 currencies; all 22 of this
-- register's currencies are there, DAILY, with history from 1998-99. That is
-- a different service from v1, which serves ECB reference rates only - 30
-- currencies, ZAR the sole African one. Everything that previously said
-- "Frankfurter is a fallback for South Africa" was true of v1 and wrong
-- about v2.
--
-- DAILY is what matters here: it is what makes the textbook volatility
-- measure possible, the standard deviation of daily returns annualised by
-- sqrt(252). The IMF's ER dataflow is monthly, so on IMF data only the
-- sqrt(12) monthly equivalent can be computed. Verified that the series is
-- TRADING days, not calendar days - August 2026 returns 22 quotes, no
-- weekends - which is what makes 252 the correct factor.
--
-- Currencies live here, not in Python. XOF serves six of these countries and
-- XAF one more: both CFA francs are pegged to the euro at a fixed parity, so
-- they carry the same rate against the dollar by construction, and their
-- volatility is identical for the same reason.
('FRANKFURTER', 'FX_RATE_USD', 'USD', 'DAILY', 'DC_PER_USD',
 '{"CurrencyByCountry": {"AGO": "AOA", "BDI": "BIF", "BEN": "XOF", "BFA": "XOF", "BWA": "BWP", "CAF": "XAF", "CIV": "XOF", "CMR": "XAF", "COD": "CDF", "COG": "XAF", "COM": "KMF", "CPV": "CVE", "DJI": "DJF", "DZA": "DZD", "EGY": "EGP", "ERI": "ERN", "ETH": "ETB", "GAB": "XAF", "GHA": "GHS", "GIN": "GNF", "GMB": "GMD", "GNB": "XOF", "GNQ": "XAF", "KEN": "KES", "LBR": "LRD", "LBY": "LYD", "LSO": "LSL", "MAR": "MAD", "MDG": "MGA", "MLI": "XOF", "MOZ": "MZN", "MRT": "MRU", "MUS": "MUR", "MWI": "MWK", "NAM": "NAD", "NER": "XOF", "NGA": "NGN", "RWA": "RWF", "SDN": "SDG", "SEN": "XOF", "SLE": "SLE", "SOM": "SOS", "SSD": "SSP", "STP": "STN", "SWZ": "SZL", "SYC": "SCR", "TCD": "XAF", "TGO": "XOF", "TUN": "TND", "TZA": "TZS", "UGA": "UGX", "ZAF": "ZAR", "ZMB": "ZMW", "ZWE": "ZWG"}, "ValueScale": 1}', 10),
-- IMF second: comparison and fallback, and in practice the source of 26 of
-- the 27. XDC_USD is domestic currency per USD; EOP_RT is end of period.
-- Both are dimension values on the ER dataflow, so they live here, not in
-- Python.
('IMF_ER', 'FX_RATE_USD', 'XDC_USD', 'MONTHLY', 'DC_PER_USD',
 '{"Dataflow": "ER", "Agency": "IMF.STA", "Version": "+", "Unit": "EOP_RT", "Frequency": "M", "ValueScale": 1}', 20),
-- IMF DataMapper [2026-09-11]. The id is BARE: the chart page's "Reserves_M@ARA"
-- makes the API return the country list and no values, with HTTP 200.
('IMF_DATAMAPPER', 'RESERVES_MONTHS_IMPORT_IMF', 'Reserves_M', 'ANNUAL', 'Months',
 '{"Dataset": "ARA"}', 100),
-- TradingEconomics reserves / imports [2026-09-11]. source_indicator_code is the
-- site's own path segment. Unit and frequency are 'AS_REPORTED' because they
-- vary by market and are stored per observation. RelatedName is the row that
-- names this indicator in the page's "Related" table [2026-12-12: the
-- all-countries ListPath pages stopped carrying data in the redesign, so each
-- market's own page is read instead].
('TRADING_ECONOMICS_MACRO', 'RESERVES_FX_REPORTED', 'foreign-exchange-reserves', 'AS_REPORTED', 'AS_REPORTED',
 '{"IndicatorPath": "foreign-exchange-reserves", "RelatedName": "Foreign Exchange Reserves"}', 100),
('TRADING_ECONOMICS_MACRO', 'IMPORTS_GOODS_REPORTED', 'imports', 'AS_REPORTED', 'AS_REPORTED',
 '{"IndicatorPath": "imports", "RelatedName": "Imports"}', 100),
-- FRED mappings [2026-09-10].
--
-- source_indicator_code is 'SEE_SeriesByCountry' rather than a mnemonic,
-- because FRED has no per-indicator code to put there: the country and the
-- indicator are fused into one id. Naming one country's id in that column
-- would make the row read as if the mapping were Senegal-only.
--
-- ValueScale 0.000001 on the two dollar series: FRED returns raw USD
-- (8,681,000,000) and this register stores US$ millions. Tunisia's FRED
-- reserves and the IMF's agree to 1.3% for 2024 once scaled - which is the
-- corroboration this source was added for, and would have been invisible
-- had the scale been left alone.
--
-- FRED is priority 30 on RESERVES_FX_USD, behind IMF (10) and Oxford (20):
-- for Tunisia it is republishing the IMF's own figure, so it must never
-- outrank the original.
--
-- WATCH THE VINTAGES. FRED marks no observation as a projection, and two of
-- these three series carry one anyway: TUNFAFARUSD and TUNBMUSD were last
-- updated 2024-11-06 and both hold a value dated 2025, which cannot be a
-- measurement of a year that had not happened. SENBRASSMIMH was updated
-- 2026-01-22 and its 2026 value is real. The ingestor sets is_forecast from
-- that comparison; there is no flag in the payload to read.
-- 43 of the register's 54, each id PROBED against /series individually
-- rather than extrapolated from the {ISO}BRASSMIMH pattern: a real id
-- returns its metadata, a wrong one returns HTTP 400. The pattern being
-- mechanical is not evidence that a given country is in it.
--
-- 7 of these are markets where Oxford publishes NO cover figure at all -
-- COM, ERI, GNB, LBR, MLI, SSD, STP - and Mali is the one that matters
-- most, having no Oxford series at any frequency. The other 36 are a
-- second, differently-based reading beside Oxford's.
--
-- ERI is confirmed but ABANDONED: it ends in 2018 and was last updated in
-- October 2024. Kept, because the profile shows each figure's own year and
-- a stale series that says so is more useful than a blank; it must not be
-- read as current.
--
-- The 11 absent: COD, DJI, DZA, EGY, LBY, MAR, MRT, NER, SDN, SOM, TUN.
-- TUNISIA is among them - which is why Tunisia's cover figure is DERIVED
-- from its reserves and imports series rather than read off.
('FRED', 'RESERVES_MONTHS_IMPORT_GS', 'SEE_SeriesByCountry', 'ANNUAL', 'Months',
 '{"SeriesByCountry": {"AGO": "AGOBRASSMIMH", "BDI": "BDIBRASSMIMH", "BEN": "BENBRASSMIMH", "BFA": "BFABRASSMIMH", "BWA": "BWABRASSMIMH", "CAF": "CAFBRASSMIMH", "CIV": "CIVBRASSMIMH", "CMR": "CMRBRASSMIMH", "COG": "COGBRASSMIMH", "COM": "COMBRASSMIMH", "CPV": "CPVBRASSMIMH", "ERI": "ERIBRASSMIMH", "ETH": "ETHBRASSMIMH", "GAB": "GABBRASSMIMH", "GHA": "GHABRASSMIMH", "GIN": "GINBRASSMIMH", "GMB": "GMBBRASSMIMH", "GNB": "GNBBRASSMIMH", "GNQ": "GNQBRASSMIMH", "KEN": "KENBRASSMIMH", "LBR": "LBRBRASSMIMH", "LSO": "LSOBRASSMIMH", "MDG": "MDGBRASSMIMH", "MLI": "MLIBRASSMIMH", "MOZ": "MOZBRASSMIMH", "MUS": "MUSBRASSMIMH", "MWI": "MWIBRASSMIMH", "NAM": "NAMBRASSMIMH", "NGA": "NGABRASSMIMH", "RWA": "RWABRASSMIMH", "SEN": "SENBRASSMIMH", "SLE": "SLEBRASSMIMH", "SSD": "SSDBRASSMIMH", "STP": "STPBRASSMIMH", "SWZ": "SWZBRASSMIMH", "SYC": "SYCBRASSMIMH", "TCD": "TCDBRASSMIMH", "TGO": "TGOBRASSMIMH", "TZA": "TZABRASSMIMH", "UGA": "UGABRASSMIMH", "ZAF": "ZAFBRASSMIMH", "ZMB": "ZMBBRASSMIMH", "ZWE": "ZWEBRASSMIMH"}, "ValueScale": 1}', 100),
-- The 8 markets FRED files under {ISO}FAFARUSD, every id probed against
-- /series individually. All 8 are among the 11 with no ready-made cover
-- ratio, so this family and the BRASSMIMH family above do not overlap.
--
-- Priority 30 keeps FRED behind the IMF (10) and Oxford (20): for several
-- of these FRED is republishing the IMF's own figure, and a republisher
-- must never outrank the original it copies.
('FRED', 'RESERVES_FX_USD', 'SEE_SeriesByCountry', 'ANNUAL', 'USD_MN',
 '{"SeriesByCountry": {"DJI": "DJIFAFARUSD", "DZA": "DZAFAFARUSD", "EGY": "EGYFAFARUSD", "LBY": "LBYFAFARUSD", "MAR": "MARFAFARUSD", "MRT": "MRTFAFARUSD", "SDN": "SDNFAFARUSD", "TUN": "TUNFAFARUSD"}, "ValueScale": 1e-06}', 30),
-- The denominator, for the same 8. Carried as an indicator in its own
-- right so a derived ratio can show both of its inputs instead of asking
-- to be believed.
--
-- LBYBMUSD ENDS IN 2015 while Libya's reserves run to 2025. The derived
-- series therefore stops in 2015: unmatched years are dropped, never
-- paired with the nearest available denominator. DJIBMUSD starts in 2013
-- for the same reason at the other end.
('FRED', 'IMPORTS_GS_USD', 'SEE_SeriesByCountry', 'ANNUAL', 'USD_MN',
 '{"SeriesByCountry": {"DJI": "DJIBMUSD", "DZA": "DZABMUSD", "EGY": "EGYBMUSD", "LBY": "LBYBMUSD", "MAR": "MARBMUSD", "MRT": "MRTBMUSD", "SDN": "SDNBMUSD", "TUN": "TUNBMUSD"}, "ValueScale": 1e-06}', 100),
-- MONTHLY on the four risk series is the STARTING POINT of a chain, not a claim
-- that Oxford publishes them monthly [2026-09-28]. The ingestor asks monthly,
-- quarterly and annual, and each market keeps whichever reaches furthest: ten
-- markets carry sovereign risk measured to 2026-06 monthly while the annual
-- series stops at 2025-12, and on a tie the coarser series wins so an
-- up-sampled figure is not stored twelve times.
('OXFORD_ECONOMICS', 'SOVEREIGN_RATING_CREDR', 'CREDR', 'MONTHLY', 'CREDR_AAA_20',
 '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}, "ValueScale": 1}', 100),
('OXFORD_ECONOMICS', 'FX_RISK_EPRE', 'RXCR_EPRE', 'MONTHLY', 'EPRE_1_10',
 '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}, "ValueScale": 1}', 100),
('OXFORD_ECONOMICS', 'SOVEREIGN_RATING_EPRE', 'CREDR_EPRE', 'MONTHLY', 'EPRE_1_10',
 '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}, "ValueScale": 1}', 100),
('OXFORD_ECONOMICS', 'TRADE_CREDIT_RISK', 'TRADR', 'MONTHLY', 'TRADR_0_7',
 '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}, "ValueScale": 1}', 100)
ON CONFLICT (source_code, indicator_code) DO UPDATE SET
    source_indicator_code = EXCLUDED.source_indicator_code,
    frequency             = EXCLUDED.frequency,
    unit                  = EXCLUDED.unit,
    source_params         = EXCLUDED.source_params,
    priority              = EXCLUDED.priority;

-- 5. Insert Methodology
INSERT INTO methodologies (version, name) VALUES
('v1.0.0-draft', 'Draft Initial Risk Methodology')
ON CONFLICT (version) DO NOTHING;

-- 6. Insert Methodology Indicator Configurations
-- 6-indicator configuration now that SOVEREIGN_RISK exists. Weights
-- rebalanced explicitly (not left to silently renormalize via engine.py's
-- weighted_score_sum / weight_sum division) - shown here for review:
--   Before (5 indicators): 0.20 each, sum 1.000
--   After  (6 indicators): 0.1667 x 5 + 0.1665 x 1 = sum 1.0000
-- Still leaves GDP_GROWTH/INFLATION in the composite (SPEC §9 excludes
-- them) - not fixed here, a natural next step now that the register
-- itself exists to test against.
--
-- ON CONFLICT ... DO UPDATE, not DO NOTHING: weight/lookback/imputation
-- are methodology configuration, not officer-entered data, so they
-- should self-correct on reseed rather than leaving stale values from a
-- previous version of this file (this is what actually applies the
-- weight rebalance above - no separate UPDATE needed).
--
-- SOVEREIGN_RISK/REGULATORY_RISK: STRICT -> LOCF. Both had their entry
-- forms removed (manual-input reduction), leaving no UI path to create a
-- fresh dated value - under STRICT that meant recalculating for any new
-- date silently failed (no exact-date match, and Override can't create a
-- new key - it can only replace a value that already has an assessment).
-- LOCF matches GDP_GROWTH/INFLATION's existing behavior and is the more
-- honest fit anyway: both are meant to be infrequently-updated external
-- data once real ingestion exists (WGI is annual; agency ratings change
-- rarely). Carried-forward values are flagged is_imputed=true, already
-- surfaced by the profile page's Imputation Notice and the All Countries
-- page's Status column.
--
-- Caveat, not hidden: SPEC.md §3's sovereign table has its own staleness
-- rule - "Old" (no 2025/2026 rating action) scores 1, it doesn't carry
-- the last real rating forward indefinitely. Plain LOCF doesn't implement
-- that degradation - it's a pragmatic interim fix, clearly flagged as
-- imputed, not a claim this now matches SPEC's sovereign-specific rule.
-- REGULATORY_RISK has no equivalent rule, so LOCF is a clean fit there.
-- TRANSFER_REPATRIATION stays STRICT - SPEC §2 frames it as active,
-- ongoing judgment, and it still has a working entry form.
INSERT INTO methodology_indicator_configs (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('a0000000-0000-0000-0000-000000000001', 'v1.0.0-draft', 'GDP_GROWTH', 0.1667, 730, 'LOCF'),
('a0000000-0000-0000-0000-000000000002', 'v1.0.0-draft', 'INFLATION', 0.1667, 730, 'LOCF'),
('a0000000-0000-0000-0000-000000000003', 'v1.0.0-draft', 'TRANSFER_REPATRIATION', 0.1667, 365, 'STRICT'),
('a0000000-0000-0000-0000-000000000004', 'v1.0.0-draft', 'REGULATORY_RISK', 0.1667, 730, 'LOCF'),
('a0000000-0000-0000-0000-000000000005', 'v1.0.0-draft', 'FX_CONVERTIBILITY_RISK', 0.1667, 365, 'STRICT'),
('a0000000-0000-0000-0000-000000000007', 'v1.0.0-draft', 'SOVEREIGN_RISK', 0.1665, 730, 'LOCF')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    weight = EXCLUDED.weight,
    lookback_window_days = EXCLUDED.lookback_window_days,
    imputation_strategy = EXCLUDED.imputation_strategy;

-- 7. Insert Methodology Indicator Bands
--
-- ON CONFLICT target below matches methodology_indicator_bands_unique_band,
-- a NULL-safe unique index added in 20260728000000_initial_schema.sql
-- (indicator_config_id, lower_bound, upper_bound and input_value_exact are
-- nullable, and a plain UNIQUE constraint would not catch duplicates on
-- rows with NULLs — which is most of these rows). Previously this was a
-- bare "ON CONFLICT DO NOTHING" with no backing constraint, so re-running
-- this seed against the database silently duplicated every band row.
--
-- DO UPDATE SET score = EXCLUDED.score (not DO NOTHING): bands are
-- methodology configuration, not officer-entered data, so they should
-- self-correct on reseed - same principle as methodology_indicator_configs'
-- weight/lookback/imputation columns. This is not hypothetical: GDP_GROWTH
-- and INFLATION's bounds never changed across the 1-5 rescale, only their
-- scores did, so with DO NOTHING every reseed since then silently kept
-- the ORIGINAL 0-10-scale scores (9.5, 6.5, 10.0...) live in the database
-- despite this file saying otherwise - discovered when a real country's
-- GDP_GROWTH score of 1 (should have been 5) showed up wrong in a chart.
--
-- Real GDP Growth Bands: Higher growth is lower risk.
-- SPEC.md §1: 1-5 scale, 5 = best/lowest risk. SPEC §9: GDP_GROWTH is a
-- supporting indicator scheduled to leave the composite in a separate
-- future change — rescaled minimally (rank order preserved, spread evenly
-- 1-5), not worth deriving bespoke methodology for an indicator that's
-- going away. Bounds unchanged, only score changes.
INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('a0000000-0000-0000-0000-000000000001', 4.0, NULL, NULL, 5.0),
('a0000000-0000-0000-0000-000000000001', 2.0, 4.0, NULL, 4.0),
('a0000000-0000-0000-0000-000000000001', 0.0, 2.0, NULL, 2.0),
('a0000000-0000-0000-0000-000000000001', NULL, 0.0, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;

-- Inflation Bands: Stable inflation (~2%) is low risk, high inflation is high risk. Deflation is also moderate risk.
-- SPEC.md §1: 1-5 scale, 5 = best/lowest risk. SPEC §9: INFLATION is a
-- supporting indicator scheduled to leave the composite in a separate
-- future change — rescaled minimally. Deflation intentionally sits in the
-- middle of the risk ranking (between 3-6% and 6-15% inflation), matching
-- the original "deflation is also moderate risk" intent, not a straight
-- walk through the bounds. Bounds unchanged, only score changes.
INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('a0000000-0000-0000-0000-000000000002', NULL, 0.0, NULL, 3.0),
('a0000000-0000-0000-0000-000000000002', 0.0, 3.0, NULL, 5.0),
('a0000000-0000-0000-0000-000000000002', 3.0, 6.0, NULL, 4.0),
('a0000000-0000-0000-0000-000000000002', 6.0, 15.0, NULL, 2.0),
('a0000000-0000-0000-0000-000000000002', 15.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;

-- Transfer & Repatriation Bands: direct 1-5 passthrough.
-- Replaces the old PROVISIONAL LOW/MEDIUM/HIGH/CRITICAL categories
-- (removed by 20260801000000_register_27_countries.sql). The register
-- workbook's own Data Sources tab documents this dimension as
-- "Input (judgment)... Risk function / deal-team & portfolio-ops
-- judgment" - entered directly as a 1-5 score, not a category - so bands
-- here are simply an identity lookup (SPEC §1: 5 = best/lowest risk).
-- frontend/app.py's qualitative-assessment form matches: a 1-5 selector,
-- not a LOW/MEDIUM/HIGH/CRITICAL dropdown.
INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('a0000000-0000-0000-0000-000000000003', NULL, NULL, '1', 1.0),
('a0000000-0000-0000-0000-000000000003', NULL, NULL, '2', 2.0),
('a0000000-0000-0000-0000-000000000003', NULL, NULL, '3', 3.0),
('a0000000-0000-0000-0000-000000000003', NULL, NULL, '4', 4.0),
('a0000000-0000-0000-0000-000000000003', NULL, NULL, '5', 5.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;

-- Regulatory Risk Bands: SPEC.md §4's WGI label table.
-- Replaces the old credit-rating-letter bands (removed by
-- 20260801000000_register_27_countries.sql) - those were borrowed from
-- SPEC §3's shape as a stand-in, but this indicator actually represents
-- SPEC dimension 4 (WGI Regulatory Quality), and the register workbook's
-- "Regulatory risk assessement" column uses exactly this label vocabulary
-- (Low/Moderate/Elevated/High/Very High), confirmed via the workbook's
-- own Allowed Values tab. Still doesn't fix the deeper gap that this is
-- an analyst-entered label, not a real WGI percentile from the World Bank
-- API (separate, already-flagged divergence - no percentile ingestion
-- exists yet).
INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('a0000000-0000-0000-0000-000000000004', NULL, NULL, 'Low', 5.0),
('a0000000-0000-0000-0000-000000000004', NULL, NULL, 'Moderate', 4.0),
('a0000000-0000-0000-0000-000000000004', NULL, NULL, 'Elevated', 3.0),
('a0000000-0000-0000-0000-000000000004', NULL, NULL, 'High', 2.0),
('a0000000-0000-0000-0000-000000000004', NULL, NULL, 'Very High', 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;

-- FX Convertibility Risk Bands: currency-volatility proxy, PROVISIONAL.
-- Replaces the old FULLY_CONVERTIBLE/RESTRICTED/NON_CONVERTIBLE bands
-- (removed by 20260801000000_register_27_countries.sql) with
-- Low/Medium/Medium-High/High - the register workbook's real "FX
-- unavailability or conversion risk" vocabulary (confirmed via its
-- Allowed Values tab), repurposed for now as a currency-volatility proxy
-- per instruction, pending real Oxford Economics volatility data. This is
-- STILL only half of SPEC §5's grid (no reserves combination): reserves
-- are now really ingested from Oxford Economics (section 4) and shown on
-- the profile, but they are NOT combined into this score. Completing
-- SPEC §5's grid is a methodology decision, not an ingestion one.
INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('a0000000-0000-0000-0000-000000000005', NULL, NULL, 'Low', 5.0),
('a0000000-0000-0000-0000-000000000005', NULL, NULL, 'Medium', 4.0),
('a0000000-0000-0000-0000-000000000005', NULL, NULL, 'Medium-High', 2.0),
('a0000000-0000-0000-0000-000000000005', NULL, NULL, 'High', 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;

-- Sovereign Risk Bands: SPEC.md §3's full rating table (S&P/Fitch letters
-- and Moody's notches, both land in the same five score buckets - the
-- Moody's "Baa3 … Aaa" range for score 5 is expanded here using the
-- standard, unambiguous Moody's notch order; SPEC itself doesn't spell
-- out each notch). "Old" (no 2025/2026 action from any agency) and "NA"
-- (never rated) score 1, per SPEC §3. Same fixture used in
-- backend/tests/test_sovereign_scoring.py. Seeded with the full table,
-- not just ratings the current 27 countries use, so a future rating
-- change doesn't need a migration.
INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'AAA', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'AA+', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'AA', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'AA-', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'A+', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'A', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'A-', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'BBB+', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'BBB', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'BBB-', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Aaa', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Aa1', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Aa2', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Aa3', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'A1', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'A2', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'A3', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Baa1', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Baa2', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Baa3', 5.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'BB+', 4.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'BB', 4.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'BB-', 4.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Ba1', 4.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Ba2', 4.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Ba3', 4.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'B+', 3.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'B', 3.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'B-', 3.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'B1', 3.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'B2', 3.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'B3', 3.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'CCC+', 2.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'CCC', 2.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'CCC-', 2.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Caa1', 2.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Caa2', 2.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Caa3', 2.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'SD', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'D', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'RD', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'CC', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'C', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Ca', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'Old', 1.0),
('a0000000-0000-0000-0000-000000000007', NULL, NULL, 'NA', 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;

-- Expropriation Risk bands intentionally removed — EXPROPRIATION_RISK is no
-- longer a methodology_indicator_configs entry (see note above section 6),
-- so it has no bands to seed. Expropriation is now handled entirely via
-- the expropriation_flags table / v_latest_expropriation_flags view
-- (20260730000000_expropriation_flag.sql), read directly by the frontend,
-- never through map_value_to_score.

-- 7b. Sovereign rating notch scale
--
-- Ordering within a band, for the two things band score cannot do: plot a
-- rating history, and tell an upgrade from a downgrade (B+ -> B is a
-- downgrade; both band to 3). Not a risk score — SPEC.md §3's band table
-- above remains the only thing that assigns one.
--
-- notch ascends with credit quality (1 = default, 22 = AAA/Aaa). The two
-- scales are aligned exactly as SPEC §3 states: "Aaa=AAA, Ba1=BB+, B1=B+,
-- Caa1=CCC+". sp_equivalent is the S&P notation at the same notch, so both
-- agencies can be drawn on one axis.
--
-- INTERPOLATED, NOT FROM SPEC — the distressed end. SPEC §3's score-1 row
-- lumps S&P's {SD, D, RD, CC, C} and Moody's {Ca, C} together without
-- ordering them or aligning the two scales. Everything at notch 1-3 below is
-- therefore a judgment call (confirmed 2026-09-07): CCC- > CC > C > SD/D/RD,
-- with Ca level with CC and Moody's C level with S&P C. It affects only
-- chart shape and the direction of a move between two distressed ratings —
-- every rating here bands to 1 regardless, so no composite score depends on
-- it. Correct it here if the risk function rules otherwise.
--
-- ON CONFLICT DO UPDATE: this is methodology configuration, so it
-- self-corrects on reseed, like the bands and weights above.
INSERT INTO sovereign_rating_scale (agency_scale, rating, notch, sp_equivalent) VALUES
('S&P', 'AAA', 22, 'AAA'),
('S&P', 'AA+', 21, 'AA+'),
('S&P', 'AA', 20, 'AA'),
('S&P', 'AA-', 19, 'AA-'),
('S&P', 'A+', 18, 'A+'),
('S&P', 'A', 17, 'A'),
('S&P', 'A-', 16, 'A-'),
('S&P', 'BBB+', 15, 'BBB+'),
('S&P', 'BBB', 14, 'BBB'),
('S&P', 'BBB-', 13, 'BBB-'),
('S&P', 'BB+', 12, 'BB+'),
('S&P', 'BB', 11, 'BB'),
('S&P', 'BB-', 10, 'BB-'),
('S&P', 'B+', 9, 'B+'),
('S&P', 'B', 8, 'B'),
('S&P', 'B-', 7, 'B-'),
('S&P', 'CCC+', 6, 'CCC+'),
('S&P', 'CCC', 5, 'CCC'),
('S&P', 'CCC-', 4, 'CCC-'),
('S&P', 'CC', 3, 'CC'),
('S&P', 'C', 2, 'C'),
('S&P', 'SD', 1, 'SD'),
('S&P', 'D', 1, 'SD'),
('S&P', 'RD', 1, 'SD'),
('Moody''s', 'Aaa', 22, 'AAA'),
('Moody''s', 'Aa1', 21, 'AA+'),
('Moody''s', 'Aa2', 20, 'AA'),
('Moody''s', 'Aa3', 19, 'AA-'),
('Moody''s', 'A1', 18, 'A+'),
('Moody''s', 'A2', 17, 'A'),
('Moody''s', 'A3', 16, 'A-'),
('Moody''s', 'Baa1', 15, 'BBB+'),
('Moody''s', 'Baa2', 14, 'BBB'),
('Moody''s', 'Baa3', 13, 'BBB-'),
('Moody''s', 'Ba1', 12, 'BB+'),
('Moody''s', 'Ba2', 11, 'BB'),
('Moody''s', 'Ba3', 10, 'BB-'),
('Moody''s', 'B1', 9, 'B+'),
('Moody''s', 'B2', 8, 'B'),
('Moody''s', 'B3', 7, 'B-'),
('Moody''s', 'Caa1', 6, 'CCC+'),
('Moody''s', 'Caa2', 5, 'CCC'),
('Moody''s', 'Caa3', 4, 'CCC-'),
('Moody''s', 'Ca', 3, 'CC'),
('Moody''s', 'C', 2, 'C')
ON CONFLICT (agency_scale, rating) DO UPDATE SET
    notch = EXCLUDED.notch,
    sp_equivalent = EXCLUDED.sp_equivalent;

-- Oxford Economics credit-rating scale (indicator CREDR, units "AAA=20").
--
-- DERIVED FROM notch, not transcribed. This register's scale has 22 points
-- because it keeps CC, C and SD/D/RD apart; Oxford's has 20 because it
-- collapses everything at or below CC into one. So the mapping is
-- notch - 2, floored at 1:
--
--     AAA  notch 22 -> 20        BBB- notch 13 -> 11
--     AA+  notch 21 -> 19        CCC+ notch  6 ->  4
--     ...                        CCC- notch  4 ->  2
--     BBB+ notch 15 -> 13        CC/C/SD/D/RD  ->  1
--
-- Verified against observed S&P ratings: Ethiopia CREDR 1.00 at S&P SD,
-- Burkina Faso 4.00 at CCC+, Mauritius 11.00 at BBB-.
--
-- It REPLACED epre_score as the scale that SCORES a sovereign: epre_score is
-- built from Oxford's published "Sovereign Credit Rating (CREDR_EPRE)"
-- glossary table, and that table does not describe the CREDR_EPRE series this
-- subscription returns - it converts Ethiopia, in selective default, to
-- "BB+/BB", and every market to a rating better than the agencies assign. See
-- SPEC.md. EPRE is never scored.
UPDATE sovereign_rating_scale SET credr_score = MAX(1, notch - 2);

-- Oxford EPRE scale (indicator CREDR_EPRE, 1-10, 1 = LOWEST risk - the
-- opposite direction to credr_score above, over a different range).
--
-- STILL SEEDED, because the column is still read: the dashboard DISPLAYS what
-- Oxford's own table would call each EPRE figure ("3.8/10 -> A-/BBB+"), beside
-- the agency ratings, which is what makes that table's optimism visible on
-- screen. backend/scoring/epre.py reads the bounds and the bands from here and
-- REFUSES to convert when the column is empty, so a database seeded without
-- this line takes the All Countries page down with it.
--
-- DERIVED FROM notch, not transcribed. Oxford's table walks the agency scale
-- in PAIRS from the top - AAA/AA+ = 1, AA/AA- = 2 ... CCC+/CCC = 9 - and
-- collapses CCC- and everything below it into 10:
--
--     epre_score = MIN(10, CEIL((23 - notch) / 2))
--
-- written with SQLite's integer division, where (n + 1) / 2 is CEIL(n / 2).
-- Reproduces all 45 rows of the scale exactly.
UPDATE sovereign_rating_scale SET epre_score = MIN(10, (24 - notch) / 2);

-- 7b. FX volatility bands (Option B: annualised stdev of monthly returns)
--
-- Seeded under a SEPARATE methodology version so they cannot reach the live
-- composite. backend/scoring/engine.py scores every indicator that has a
-- methodology_indicator_configs row for the ACTIVE version, so putting
-- FX_VOLATILITY under v1.0.0-draft would silently add a sixth input and move
-- every country's score. The bands have to live in seed data (SPEC.md: no
-- band values in Python), and this is how they do that without being scored.
--
-- Replacing FX_CONVERTIBILITY_RISK's qualitative proxy with this measure is
-- a deliberate methodology change: move the config row to v1.0.0-draft, set
-- the weights, and recalculate. Not done here.
--
-- Thresholds as specified: <5 -> 5, 5-15 -> 4 ... rescaled to the volatility
-- ranges agreed for Option B, since a standard deviation and a net variation
-- are not the same quantity and cannot share bounds. Bounds are
-- LOWER-INCLUSIVE, UPPER-EXCLUSIVE.
--
-- lookback_window_days is 365 - TWELVE months, as specified. It was briefly
-- 400 (thirteen months), which is not a rounding detail: South Africa sits on
-- the 10% band boundary and moved between score 3 and 4 depending on which
-- window ran. The window is methodology and is read from this row; nothing in
-- Python may assume it.
--
-- [2026-09-11] 365 -> 1095: THREE years, by decision. The three-year figure
-- drives the score; the twelve-month figure is still computed and shown
-- beside it as context. A longer window is steadier - one bad quarter moves
-- it less - but it is also slower to register a new crisis, which is why
-- the twelve-month figure stays on screen. The bands above were set with a
-- twelve-month window in mind; whether they suit three years is a question
-- for the methodology review, noted here so the change is not mistaken for
-- a recalibration.
INSERT INTO methodologies (version, name) VALUES
('v1.1.0-fx-volatility-draft', 'FX volatility bands, not yet scored')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000001', 'v1.1.0-fx-volatility-draft', 'FX_VOLATILITY', 1.0, 1095, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    weight = EXCLUDED.weight,
    lookback_window_days = EXCLUDED.lookback_window_days;

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000001', NULL,  5.0,  NULL, 5.0),
('b0000000-0000-0000-0000-000000000001',  5.0, 10.0,  NULL, 4.0),
('b0000000-0000-0000-0000-000000000001', 10.0, 15.0,  NULL, 3.0),
('b0000000-0000-0000-0000-000000000001', 15.0, 25.0,  NULL, 2.0),
('b0000000-0000-0000-0000-000000000001', 25.0, NULL,  NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
DO UPDATE SET score = EXCLUDED.score;

-- Reserves cover resolution [2026-09-11], NOT SCORED. Its own draft version
-- for the same reason as the volatility bands above: a config row under the
-- ACTIVE version would add an input to every composite.
--
-- lookback_window_days = 730 is the FRESHNESS GATE: a measured months-of-
-- cover figure older than 24 months stops counting, and the resolver falls
-- back or asks the analyst. 24, not 12, because ten markets' latest Oxford
-- MEASUREMENT is 2024 - Oxford marks everything after as forecast - and a
-- 12-month gate would flag all of them. Tighten it here; nothing in Python
-- assumes the number.
INSERT INTO methodologies (version, name) VALUES
('v1.2.0-reserves-draft', 'Reserves cover resolution, not yet scored')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000002', 'v1.2.0-reserves-draft', 'RESERVES_MONTHS_IMPORT', 1.0, 730, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    lookback_window_days = EXCLUDED.lookback_window_days;

-- Reserves cover BANDS - Operating Reference v1.0, 16 September 2026
-- [replaces the 8/6/4/2 table seeded 2026-09-14]:
--
--     6 and above = 5 | 4 to under 6 = 4 | 3 to under 4 = 3
--     2 to under 3 = 2 | under 2 = 1
--
-- Same convention as the volatility bands above: lower-inclusive,
-- upper-exclusive, NULL = unbounded, so exactly 6.00 months scores 5 and only
-- 5 - which is also how the Operating Reference states it in words ("4 to
-- under 6"), so the table and the document agree by construction.
--
-- The DELETE below is deliberate and must stay. Bands are upserted BY BOUND,
-- so replacing a table with one whose bounds differ would leave the old rows
-- beside the new ones and a value would match whichever came first, scoring
-- against a table nobody can see. Re-stating the whole table each bootstrap
-- is what keeps it authoritative.
--
-- These are NOT the SPEC section 5 grid, which crosses reserve cover with FX
-- convertibility and is what the FX-regime dimension still scores. This table
-- scores the Reserves section alone and enters no composite yet: the whole
-- composite methodology is being restructured, with the indicators separated
-- out, and these bands join it then.
--
-- There is deliberately no 0 row. "No figure from any source" is the absence
-- of a measurement rather than a low one, so the dashboard shows it as the
-- no-data state; a 0 in the table would also break the register's 1-5 scale.
-- The supervisor's own run shows why that matters: fourteen currency-union
-- rows there carry a literal 0 where the union figure has not been entered,
-- and every one of them scores 1 - the worst band - from a placeholder.
DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000002';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000002', NULL, 2.0, NULL, 1.0),
('b0000000-0000-0000-0000-000000000002',  2.0, 3.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000002',  3.0, 4.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000002',  4.0, 6.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000002',  6.0, NULL, NULL, 5.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
DO UPDATE SET score = EXCLUDED.score;


-- Sovereign fallback freshness [2026-09-14]. How old Oxford's own rating
-- figure may be before it stops standing in for a missing agency rating.
--
-- 730 days, matching the reserves gate above and for the same reason:
-- Oxford's annual series are published a year or more behind, so a 12-month
-- gate would refuse almost all of them, while no gate at all scores markets
-- from figures that have aged out entirely - Algeria's latest MEASURED CREDR
-- is 2020, Libya and Sudan 2016. Refusing an agency rating for being over a
-- year old and then scoring from a six-year-old Oxford number is the defect
-- this register exists to prevent. Tighten it here; nothing in Python
-- assumes the number.
INSERT INTO methodologies (version, name) VALUES
('v1.3.0-sovereign-fallback-draft', 'Oxford sovereign fallback, freshness gate')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000003', 'v1.3.0-sovereign-fallback-draft', 'SOVEREIGN_RATING_CREDR', 1.0, 730, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    lookback_window_days = EXCLUDED.lookback_window_days;

-- Governance BANDS - Operating Reference v1.0, 16 September 2026:
--
--     75 and above = 5 | 50 to under 75 = 4 | 30 to under 50 = 3
--     15 to under 30 = 2 | under 15 = 1
--
-- One table, applied to political stability, regulatory quality and rule of
-- law alike, as the Operating Reference specifies - and applied to the
-- ABSOLUTE 0-100 governance score the World Bank publishes since its 2025 WGI
-- revision [decision 2026-09-17]. That score measures a country's LEVEL of
-- governance on a fixed scale, anchored between two constructed benchmark
-- countries; it is ingested raw from GOV_WGI_*.SC (source 3) and was checked
-- identical to a fresh API pull for all 54 markets on all three indicators.
--
-- Two properties of that scale follow from its construction and are worth
-- knowing when reading scores: no real economy reaches the worst benchmark, so
-- in the 2024 release nobody in the world scores under 15 (the lowest is 18.9)
-- and band 1 is empty; and the register's markets sit mostly in bands 3 and 4.
-- A percentile rank was built as an alternative and removed by decision - the
-- World Bank no longer publishes one, and the scale chosen is its own.
--
-- Own draft version, so nothing enters a composite until the composite formula
-- itself is rebuilt. The DELETE keeps the table authoritative - see the
-- reserves bands above for why.
INSERT INTO methodologies (version, name) VALUES
('v1.4.0-governance-draft', 'WGI governance bands, not yet scored')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
-- 730 days is the Operating Reference's own vintage rule: "where the latest
-- vintage of a source is more than two years old at the review date, mark the
-- input stale". WGI publishes annually each September.
('b0000000-0000-0000-0000-000000000005', 'v1.4.0-governance-draft', 'WGI_GOVERNANCE_SCORE', 1.0, 730, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    lookback_window_days = EXCLUDED.lookback_window_days;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000005';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000005', NULL, 15.0, NULL, 1.0),
('b0000000-0000-0000-0000-000000000005', 15.0, 30.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000005', 30.0, 50.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000005', 50.0, 75.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000005', 75.0, NULL, NULL, 5.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
DO UPDATE SET score = EXCLUDED.score;

-- Depreciation BANDS - Operating Reference v1.0, 16 September 2026:
--
--     under 2% = 5 | 2% to under 5% = 4 | 5% to under 10% = 3
--     10% to under 20% = 2 | 20% and above = 1
--
-- Applied to the WORST rolling three-month depreciation against the USD in the
-- last 12 months, measured as the share of value the currency LOST, from
-- month-end rates of one source (Frankfurter, the IMF monthly official rate as
-- fallback) [decisions 2026-09-17]. Appreciation reads negative and scores 5.
--
-- lookback_window_days = 365 is the document's "last 12 months": the windows
-- scored are those ENDING in the twelve complete months up to the latest one
-- held. The three-month window length itself is DEPRECIATION_WINDOW_MONTHS in
-- frontend/app.py, beside the document it comes from.
--
-- Own draft version, so nothing enters a composite until the composite formula
-- is rebuilt - where this becomes half of dimension J. The DELETE keeps the
-- table authoritative, as for the reserves bands above.
INSERT INTO methodologies (version, name) VALUES
('v1.5.0-depreciation-draft', 'FX depreciation bands, not yet scored')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000006', 'v1.5.0-depreciation-draft', 'FX_DEPRECIATION_3M', 1.0, 365, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    lookback_window_days = EXCLUDED.lookback_window_days;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000006';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000006', NULL, 2.0, NULL, 5.0),
('b0000000-0000-0000-0000-000000000006', 2.0, 5.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000006', 5.0, 10.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000006', 10.0, 20.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000006', 20.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
DO UPDATE SET score = EXCLUDED.score;

-- Cumulative THIRTY-SIX-MONTH depreciation - the supervisor's table 3b
-- [2026-09-17]: below 0 = 5, below 15 = 4, below 30 = 3, below 60 = 2, 60 and
-- above = 1. % of value lost between the month-end rate 36 complete months back
-- and the latest complete month-end, on the same single series as the 3-month
-- measure. "Below 0" is appreciation. It is one of the three measures averaged
-- into the currency sub-score (backend/scoring/operating_reference.py), with the
-- 3-month depreciation and the three-year volatility (b...001).
INSERT INTO methodologies (version, name) VALUES
('v1.7.0-depreciation-36m-draft', 'Cumulative 36-month depreciation bands')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000008', 'v1.7.0-depreciation-36m-draft', 'FX_DEPRECIATION_36M', 1.0, 1095, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    lookback_window_days = EXCLUDED.lookback_window_days;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000008';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000008', NULL, 0.0, NULL, 5.0),
('b0000000-0000-0000-0000-000000000008', 0.0, 15.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000008', 15.0, 30.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000008', 30.0, 60.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000008', 60.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
DO UPDATE SET score = EXCLUDED.score;

-- Dimension K RUBRIC - Operating Reference v1.0, 16 September 2026, verbatim.
-- One rubric, used for both judgements; K is the weaker of the two.
INSERT INTO judgement_rubrics (rubric_code, level, descriptor) VALUES
('CONVERTIBILITY_TRANSFER', 5, 'No restriction on dividends, capital, interest or fees. No approval step. Hard currency freely available.'),
('CONVERTIBILITY_TRANSFER', 4, 'Routine repatriation, registration formalities only. No queue, no backlog, no rationing.'),
('CONVERTIBILITY_TRANSFER', 3, 'Reliable but documentation-heavy, central bank authorisation required. Delays in weeks. Hard currency generally obtainable.'),
('CONVERTIBILITY_TRANSFER', 2, 'Delays in months, queuing or quantitative limits, or rationed hard currency. Structuring required to achieve exit.'),
('CONVERTIBILITY_TRANSFER', 1, 'Effectively blocked or subject to case-by-case political approval, or chronic hard currency scarcity. Proceeds may be trapped.')
ON CONFLICT (rubric_code, level) DO UPDATE SET descriptor = EXCLUDED.descriptor;

-- Expropriation precedent WINDOW - Operating Reference v1.0, rule 5: "within
-- 25 years". 9131 days is 25 calendar years. Set to ten years on 2026-09-18 and
-- put back the same day [user], so the register follows the document again: a
-- precedent between ten and twenty-five years old counts, which matters for the
-- takings of the 2000s that are still the reason some markets carry a flag. The
-- dashboard reads the window back as years and the count subtracts calendar
-- years, so leap days never shift the edge. Own draft version: the flag's cap on
-- the composite (2.5) arrives with the formula.
INSERT INTO methodologies (version, name) VALUES
('v1.6.0-expropriation-draft', 'Expropriation precedent window, not yet scored')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000007', 'v1.6.0-expropriation-draft', 'EXPROPRIATION_RISK', 1.0, 9131, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    lookback_window_days = EXCLUDED.lookback_window_days;


-- Repatriation assessment scoring bands [2026-09-27].
--
-- The workbook's own "Scoring Bands" lookup, the one that turns the three
-- question scores into dimension K. It lived only in the spreadsheet, so an
-- analyst revising a market's Q1/Q2/Q3 on the profile had nothing in the
-- register to convert them with - and a second copy of the table in Python is
-- exactly what SPEC.md forbids.
--
-- RAW TOTAL IS 0-6 AND LOWER IS BETTER, the opposite direction to every other
-- band table here, because it counts concerns rather than measuring a strength.
-- Bounds are lower-inclusive and upper-exclusive like the rest, so 2 and 3 both
-- land in Moderate and 5 and 6 both in Very High, which is how the framework
-- bands them.
INSERT INTO methodologies (version, name) VALUES
('v1.9.0-repatriation-draft', 'Repatriation assessment raw total to risk score')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000010', 'v1.9.0-repatriation-draft', 'REPATRIATION_RAW_TOTAL', 1.0, 0, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    weight = EXCLUDED.weight;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000010';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000010', 0.0, 1.0, NULL, 5.0),
('b0000000-0000-0000-0000-000000000010', 1.0, 2.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000010', 2.0, 4.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000010', 4.0, 5.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000010', 5.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;


-- Repatriation assessment scoring bands [2026-09-27].
--
-- The workbook's own "Scoring Bands" lookup, the one that turns the three
-- question scores into dimension K. It lived only in the spreadsheet, so an
-- analyst revising a market's Q1/Q2/Q3 on the profile had nothing in the
-- register to convert them with - and a second copy of the table in Python is
-- exactly what SPEC.md forbids.
--
-- RAW TOTAL IS 0-6 AND LOWER IS BETTER, the opposite direction to every other
-- band table here, because it counts concerns rather than measuring a strength.
-- Bounds are lower-inclusive and upper-exclusive like the rest, so 2 and 3 both
-- land in Moderate and 5 and 6 both in Very High, which is how the framework
-- bands them.
INSERT INTO methodologies (version, name) VALUES
('v1.9.0-repatriation-draft', 'Repatriation assessment raw total to risk score')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000010', 'v1.9.0-repatriation-draft', 'REPATRIATION_RAW_TOTAL', 1.0, 0, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    weight = EXCLUDED.weight;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000010';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000010', 0.0, 1.0, NULL, 5.0),
('b0000000-0000-0000-0000-000000000010', 1.0, 2.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000010', 2.0, 4.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000010', 4.0, 5.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000010', 5.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;


-- Repatriation assessment scoring bands [2026-09-27].
--
-- The workbook's own "Scoring Bands" lookup, the one that turns the three
-- question scores into dimension K. It lived only in the spreadsheet, so an
-- analyst revising a market's Q1/Q2/Q3 on the profile had nothing in the
-- register to convert them with - and a second copy of the table in Python is
-- exactly what SPEC.md forbids.
--
-- RAW TOTAL IS 0-6 AND LOWER IS BETTER, the opposite direction to every other
-- band table here, because it counts concerns rather than measuring a strength.
-- Bounds are lower-inclusive and upper-exclusive like the rest, so 2 and 3 both
-- land in Moderate and 5 and 6 both in Very High, which is how the framework
-- bands them.
INSERT INTO methodologies (version, name) VALUES
('v1.9.0-repatriation-draft', 'Repatriation assessment raw total to risk score')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000010', 'v1.9.0-repatriation-draft', 'REPATRIATION_RAW_TOTAL', 1.0, 0, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    weight = EXCLUDED.weight;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000010';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000010', 0.0, 1.0, NULL, 5.0),
('b0000000-0000-0000-0000-000000000010', 1.0, 2.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000010', 2.0, 4.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000010', 4.0, 5.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000010', 5.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;


-- Repatriation assessment scoring bands [2026-09-27].
--
-- The workbook's own "Scoring Bands" lookup, the one that turns the three
-- question scores into dimension K. It lived only in the spreadsheet, so an
-- analyst revising a market's Q1/Q2/Q3 on the profile had nothing in the
-- register to convert them with - and a second copy of the table in Python is
-- exactly what SPEC.md forbids.
--
-- RAW TOTAL IS 0-6 AND LOWER IS BETTER, the opposite direction to every other
-- band table here, because it counts concerns rather than measuring a strength.
-- Bounds are lower-inclusive and upper-exclusive like the rest, so 2 and 3 both
-- land in Moderate and 5 and 6 both in Very High, which is how the framework
-- bands them.
INSERT INTO methodologies (version, name) VALUES
('v1.9.0-repatriation-draft', 'Repatriation assessment raw total to risk score')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000010', 'v1.9.0-repatriation-draft', 'REPATRIATION_RAW_TOTAL', 1.0, 0, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO UPDATE SET
    weight = EXCLUDED.weight;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000010';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000010', 0.0, 1.0, NULL, 5.0),
('b0000000-0000-0000-0000-000000000010', 1.0, 2.0, NULL, 4.0),
('b0000000-0000-0000-0000-000000000010', 2.0, 4.0, NULL, 3.0),
('b0000000-0000-0000-0000-000000000010', 4.0, 5.0, NULL, 2.0),
('b0000000-0000-0000-0000-000000000010', 5.0, NULL, NULL, 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
    DO UPDATE SET score = EXCLUDED.score;


-- Signal rules [2026-09-28]. Thresholds chosen against what each series
-- actually does, and anchored on the methodology's own numbers wherever it has
-- one: the reserve-cover trend threshold (1 month), the depreciation breach
-- (10% over three months), a notch on the 20-point CREDR scale, a point on the
-- 0-7 Coface scale, a band on the 1-5 repatriation scale.
--
-- Every row also watches its indicator's BAND table where it has one, so a
-- small move that crosses a scoring boundary is reported even when the move
-- itself is under the threshold - that is the move that changes the composite.
INSERT INTO signal_rules
    (indicator_code, window_days, tolerance_days, measure, direction,
     red_move, green_move, watch_bands, role, note, band_indicator) VALUES
-- Daily and monthly
('FX_RATE_USD', 90, 10, 'PCT', 'UP_BAD', 10.0, 10.0, 0, 'scored',
 'Value lost or gained against the USD over three months. 10% is the breach the currency trend marker already uses.', NULL),
('RESERVES_FX_USD', 90, 20, 'PCT', 'UP_GOOD', 10.0, 10.0, 0, 'context',
 'The reserve stock itself, over three months - it moves before the cover ratio does.', NULL),
('RESERVES_MONTHS_IMPORT', 365, 60, 'ABS', 'UP_GOOD', 1.0, 1.0, 1, 'scored',
 'Oxford months of cover against the same series a year earlier; one month is the seeded trend threshold.', NULL),
('RESERVES_MONTHS_IMPORT_GS', 365, 60, 'ABS', 'UP_GOOD', 1.0, 1.0, 0, 'context',
 'FRED goods-and-services basis. Not scored: SPEC section 5 bands are calibrated on goods only.', NULL),
('RESERVES_MONTHS_IMPORT_WDI', 400, 120, 'ABS', 'UP_GOOD', 1.0, 1.0, 0, 'context',
 'World Bank basis, total reserves over goods and services. Not scored.', NULL),
('RESERVES_MONTHS_IMPORT_IMF', 400, 120, 'ABS', 'UP_GOOD', 1.0, 1.0, 0, 'context',
 'The IMF ARA ratio. Not scored.', NULL),
('RESERVES_FX_REPORTED', 120, 45, 'PCT', 'UP_GOOD', 15.0, 15.0, 0, 'context',
 'Reserves as the central bank reports them, in local units - the freshest reading, and an input to the calculated cover.', NULL),
('IMPORTS_GOODS_REPORTED', 400, 120, 'PCT', 'UP_BAD', 25.0, NULL, 0, 'context',
 'The denominator of the calculated cover: a jump in imports cuts the ratio without reserves moving.', NULL),
-- Annual
('POLITICAL_STABILITY_WGI', 400, 200, 'ABS', 'UP_GOOD', 5.0, 5.0, 1, 'scored',
 'Five points on the 0-100 absolute score, or any crossing of the 75/50/30/15 bands.', 'WGI_GOVERNANCE_SCORE'),
('REGULATORY_QUALITY_WGI', 400, 200, 'ABS', 'UP_GOOD', 5.0, 5.0, 1, 'scored',
 'The same five points, and the same shared governance band table.', 'WGI_GOVERNANCE_SCORE'),
('RULE_OF_LAW_WGI', 400, 200, 'ABS', 'UP_GOOD', 5.0, 5.0, 1, 'scored',
 'The same five points, and the same shared governance band table.', 'WGI_GOVERNANCE_SCORE'),
('VOICE_ACCOUNTABILITY_WGI', 400, 200, 'ABS', 'UP_GOOD', 5.0, 5.0, 1, 'context',
 'Shown, not scored. The same five points and governance band table as the three that score.', 'WGI_GOVERNANCE_SCORE'),
('GOVERNMENT_EFFECTIVENESS_WGI', 400, 200, 'ABS', 'UP_GOOD', 5.0, 5.0, 1, 'context',
 'Shown, not scored. The same five points and governance band table as the three that score.', 'WGI_GOVERNANCE_SCORE'),
('CONTROL_OF_CORRUPTION_WGI', 400, 200, 'ABS', 'UP_GOOD', 5.0, 5.0, 1, 'context',
 'Shown, not scored. The same five points and governance band table as the three that score.', 'WGI_GOVERNANCE_SCORE'),
('SOVEREIGN_RATING_CREDR', 400, 200, 'ABS', 'UP_GOOD', 1.0, 1.0, 0, 'context',
 'One point on Oxford AAA=20 is about one notch. Scored only where no agency rates the market.', NULL),
('SOVEREIGN_RATING_EPRE', 400, 200, 'ABS', 'UP_BAD', 1.0, 1.0, 0, 'context',
 'Oxford EPRE, 1 = lowest risk, so a rise is a deterioration. Never scored.', NULL),
('FX_RISK_EPRE', 400, 200, 'ABS', 'UP_BAD', 1.0, 1.0, 0, 'context',
 'Oxford exchange-rate risk, 1 = lowest risk, so a rise is a deterioration. Never scored.', NULL),
('TRADE_CREDIT_RISK', 400, 200, 'ABS', 'UP_GOOD', 1.0, 1.0, 0, 'context',
 'Coface via Oxford, 0-7 where 7 is the lowest risk.', NULL),
('INFLATION', 400, 200, 'ABS', 'UP_BAD', 5.0, 5.0, 1, 'context',
 'Five percentage points year on year.', NULL),
-- Band-watching is OFF for growth, deliberately [2026-09-28]. Its band table
-- has four bands for five scores - there is no 3 - because it was rescaled
-- minimally when GDP left the composite, so a crossing reads as a two-band
-- move for a fraction of a point: Tunisia 1.61% -> 2.49% showed "band 2 -> 4".
-- The three-point threshold catches every real move; the band table is left
-- alone because changing it is a methodology decision and nothing scores from
-- it.
('GDP_GROWTH', 400, 200, 'ABS', 'UP_GOOD', 3.0, 3.0, 0, 'context',
 'Three percentage points year on year. Growth turning negative shows as the move itself.', NULL),
-- Judgements and categories
('REPATRIATION_RISK_SCORE', 800, 800, 'ABS', 'UP_GOOD', 1.0, 1.0, 0, 'scored',
 'A whole band on the 1-5 scale, 5 = lowest risk.', NULL),
('LIC_DSA_RISK', 800, 800, 'CATEGORY', 'UP_GOOD', 1.0, 1.0, 0, 'scored',
 'Low / Moderate / High / In debt distress, compared through the seeded band scores.', NULL),
('SOVEREIGN_RISK', 800, 800, 'CATEGORY', 'UP_GOOD', 1.0, 1.0, 0, 'scored',
 'The weakest agency rating, by band score. Agency actions are reported separately as upgrades and downgrades.', NULL)
ON CONFLICT (indicator_code) DO UPDATE SET
    band_indicator = excluded.band_indicator,
    window_days = excluded.window_days,
    tolerance_days = excluded.tolerance_days,
    measure = excluded.measure,
    direction = excluded.direction,
    red_move = excluded.red_move,
    green_move = excluded.green_move,
    watch_bands = excluded.watch_bands,
    role = excluded.role,
    note = excluded.note;


-- 8. Insert Tier Thresholds
--
-- ON CONFLICT target matches the (methodology_version, tier_name) UNIQUE
-- constraint added on tier_thresholds in 20260728000000_initial_schema.sql
-- (previously a bare, unbacked "ON CONFLICT DO NOTHING" — same issue as
-- the bands above).
--
-- SPEC.md §6 appetite tiers, on the 1-5 scale (§1: 5 = best/lowest risk).
-- 5 rows, not SPEC's literal 6: "Enhanced monitoring" (<=2.5 AND trend
-- deteriorating) and "High risk - IC notification" (<=2.5) cover the exact
-- same numeric range and are distinguished only by trend, which has no
-- data source anywhere in this schema yet (SPEC §6 itself calls trend
-- "currently pure judgment with no evidence base"). Seeding both as
-- separate rows with identical bounds would make the frontend's tier
-- lookup (WHERE overall_score BETWEEN lower_bound AND upper_bound, LIMIT 1)
-- pick one nondeterministically. Merged into one row below; the officer
-- must pick the specific governance track by hand until trend is modeled -
-- consistent with SPEC §6's requirement that the officer's judgment can
-- always override the computed suggestion.
-- LABELS ARE BAND NAMES ONLY [2026-09-07, by instruction]. These rows used
-- to carry the process consequence in the name ('Moderate - standard +
-- annex', 'High risk - review required (<=2.5)'). The consequence is still
-- the methodology - SPEC §6's table is unchanged and remains authoritative -
-- it is just no longer shown on screen.
--
-- This is arguably the more honest label anyway. SPEC §6 makes the appetite
-- TIER a judgment ("Input (judgment) ... not a mechanical average"), and
-- nothing here stores an officer's actual tier decision yet, so what this
-- table really provides is the BAND (SPEC §6's band table, CONFIRMED and
-- purely derived). SPEC.md's terminology: band = "the descriptive label
-- for a composite range"; appetite tier = "the process consequence.
-- Judgment, not a formula." The column is still called tier_name.
DELETE FROM tier_thresholds
WHERE methodology_version = 'v1.0.0-draft'
  AND tier_name NOT IN ('Severe', 'High risk', 'Moderate', 'Good', 'Excellent');

-- Composite BANDS - Operating Reference v1.0, 16 September 2026 [replaces the
-- five-band table with "Severe" on 2026-09-17]:
--
--     O = IFS(N >= 4.5, "Excellent", N >= 3.5, "Good", N >= 2.6, "Moderate",
--             TRUE, "High risk")
--
-- FOUR bands. The old fifth, "Severe" (1.0-1.5), is not a band in the Operating
-- Reference: a composite at or below 1.5 is the "ExCo pre-approval" APPETITE
-- TIER, a process consequence built with the trend, not a label here.
--
-- Ranges are inclusive at both ends in tenths (the lookup is lower <= N <=
-- upper), which is exactly "at or above" because the composite is rounded to
-- one decimal - by the engine now, and by the Operating Reference's own
-- ROUND(AVERAGE(I:L), 1).
--
-- The DELETE is required: tier_thresholds upserts by name, so a band dropped
-- from this list would otherwise stay in the database and keep matching.
--
-- They belong to the OPERATING REFERENCE methodology [2026-09-17, step 6]:
-- the composite is N = MIN(ROUND(AVERAGE(I:L), 1), 2.5 if a valid flag),
-- computed by backend/scoring/operating_reference.py from the inputs
-- backend/operating_reference_inputs.py gathers. The dashboard scores with the
-- newest methodology that HAS tier thresholds, so moving the bands here is
-- what replaces the six-input weighted average - v1.0.0-draft keeps its
-- configs and band tables (the sovereign and regulatory label bands are still
-- read from it) and its stored composites stay on the record, but it no
-- longer has bands and is no longer offered. [Decision: "replace the current
-- composite directly".]
INSERT INTO methodologies (version, name) VALUES
('v2.0.0-operating-reference', 'Operating Reference v1.0 - four dimensions, equally weighted, expropriation cap')
ON CONFLICT (version) DO NOTHING;

DELETE FROM tier_thresholds WHERE methodology_version = 'v1.0.0-draft';
DELETE FROM tier_thresholds WHERE methodology_version = 'v2.0.0-operating-reference';

INSERT INTO tier_thresholds (methodology_version, tier_name, lower_bound, upper_bound, qualitative_assessment) VALUES
('v2.0.0-operating-reference', 'High risk', 1.0, 2.5,
 'Severe country risk. IC notification, enhanced structuring and political risk insurance consideration before commitment.'),
('v2.0.0-operating-reference', 'Moderate', 2.6, 3.4,
 'Material country risk. Standard process with a country risk annex; FX and repatriation assessment required.'),
('v2.0.0-operating-reference', 'Good', 3.5, 4.4,
 'Contained country risk. Standard investment process; monitor at the normal cycle.'),
('v2.0.0-operating-reference', 'Excellent', 4.5, 5.0,
 'Low country risk. Standard investment process; no country-driven structuring required.')
ON CONFLICT (methodology_version, tier_name) DO UPDATE SET
    lower_bound = EXCLUDED.lower_bound,
    upper_bound = EXCLUDED.upper_bound,
    qualitative_assessment = EXCLUDED.qualitative_assessment;


-- TREND and APPETITE TIERS - Operating Reference v1.0, sections 6 and 7
-- [2026-09-17]. The trend is a twelve-month overlay with three markers; it
-- never moves the composite, and its only mechanical effect is to move a
-- High risk country into Enhanced monitoring.
INSERT INTO methodology_parameters (methodology_version, name, value, description) VALUES
('v2.0.0-operating-reference', 'SEVERITY_COMPOSITE_CRITICAL', 0.3,
 'Signals: a composite move of at least this much in one refresh, on the composite as displayed (one decimal), is Critical [user decision 2026-12-12]. One dimension point moves the unrounded composite by 0.25, which displays as 0.2 or 0.3 depending on rounding.'),
('v2.0.0-operating-reference', 'SEVERITY_ROBUST_Z_MATERIAL', 2,
 'Signals: an indicator move at least this many times its own typical move over the same window is statistically unusual - Material. Typical = 1.4826 x the median absolute deviation of its past moves (a robust standard deviation); 2 is about the most extreme 5% of moves.'),
('v2.0.0-operating-reference', 'SEVERITY_MIN_HISTORY', 8,
 'Signals: past moves needed before an indicator''s typical move is measured; with fewer, a move cannot be called unusual.'),
('v2.0.0-operating-reference', 'CURRENCY_CRASH_PCT', 25,
 'Signals: currency crash, Frankel & Rose (1996) - a nominal depreciation against the USD of at least this many percent over twelve months ...'),
('v2.0.0-operating-reference', 'CURRENCY_CRASH_ACCELERATION_PP', 10,
 '... that is also at least this many percentage points faster than over the twelve months before. Critical.'),
('v2.0.0-operating-reference', 'RATING_DISTRESS_NOTCH', 6,
 'Signals: a rating action that crosses into or out of this notch or below (CCC+ / Caa1 on sovereign_rating_scale) - substantial credit risk, distress - is Critical.'),
('v2.0.0-operating-reference', 'RATING_CRITICAL_NOTCHES', 2,
 'Signals: a rating action of at least this many notches at once is Critical; a one-notch action is Material.'),
('v2.0.0-operating-reference', 'FX_STABILISED_BAND_PCT', 2,
 'A currency that is NOT a declared peg and whose monthly average rate stayed inside this band (high over low, %) across the 36-month scoring window is treated as administered: its currency score is withheld until an analyst reviews it. The band is the IMF''s de facto "stabilised arrangement" test (AREAER: within a 2% margin for six months or more), on monthly averages so cross-rate noise in daily quotes does not hide it.'),
('v2.0.0-operating-reference', 'CONFIG_MIN_COVERAGE', 0.8,
 'Configuration panel: a custom configuration scores a market only when the indicators present carry at least this share of the weight; the missing weight is spread proportionally and the score is labelled Partial. Below it, no composite (docs/configuration_panel.md, rule 4).'),
('v2.0.0-operating-reference', 'CONFIG_VOLATILITY_WINDOW_DAYS', 365,
 'Configuration panel: FX volatility, when weighted, is measured over this many days - the one-year observation period of market-risk practice (Basel), and the window its draft bands were set for. The three-year figure stays on screen as context; long-horizon crisis risk is the 36-month depreciation (option C, 2026-12-12).'),
('v2.0.0-operating-reference', 'RATING_JUMP_REVIEW_NOTCHES', 2,
 'A scraped rating NEWER than the one it replaces, and more than this many notches from it, is held for analyst review instead of scoring (wikipedia_ratings.py)'),
('v2.0.0-operating-reference', 'TREND_WINDOW_DAYS', 365,
 'Twelve-month overlay: each marker compares today with this many days ago'),
('v2.0.0-operating-reference', 'TREND_RESERVE_CHANGE_MONTHS', 1,
 'Marker 2: a change in reserve cover of MORE than this many months moves the marker'),
('v2.0.0-operating-reference', 'TREND_DEPRECIATION_BREACH_PCT', 10,
 'Marker 3: a worst rolling three-month depreciation ABOVE this is a breach'),
('v2.0.0-operating-reference', 'RATING_CURRENT_MONTHS', 36,
 'Rule 2: a sovereign rating is current if an agency acted within this many months; otherwise the LIC-DSA, otherwise political stability alone')
ON CONFLICT (methodology_version, name) DO UPDATE SET
    value = EXCLUDED.value, description = EXCLUDED.description;

-- LIC-DSA risk to score - Operating Reference Lookups table 9 [2026-09-17].
INSERT INTO methodologies (version, name) VALUES
('v1.8.0-lic-dsa-draft', 'LIC-DSA risk of debt distress bands (rule 2)')
ON CONFLICT (version) DO NOTHING;

INSERT INTO methodology_indicator_configs
    (id, methodology_version, indicator_code, weight, lookback_window_days, imputation_strategy) VALUES
('b0000000-0000-0000-0000-000000000009', 'v1.8.0-lic-dsa-draft', 'LIC_DSA_RISK', 1.0, 1095, 'STRICT')
ON CONFLICT (methodology_version, indicator_code) DO NOTHING;

DELETE FROM methodology_indicator_bands
 WHERE indicator_config_id = 'b0000000-0000-0000-0000-000000000009';

INSERT INTO methodology_indicator_bands (indicator_config_id, lower_bound, upper_bound, input_value_exact, score) VALUES
('b0000000-0000-0000-0000-000000000009', NULL, NULL, 'Low', 4.0),
('b0000000-0000-0000-0000-000000000009', NULL, NULL, 'Moderate', 3.0),
('b0000000-0000-0000-0000-000000000009', NULL, NULL, 'High', 2.0),
('b0000000-0000-0000-0000-000000000009', NULL, NULL, 'In debt distress', 1.0)
ON CONFLICT (indicator_config_id, COALESCE(lower_bound, -999999), COALESCE(upper_bound, 999999), COALESCE(input_value_exact, ''))
DO UPDATE SET score = EXCLUDED.score;

INSERT INTO outlook_ranks (outlook, rank) VALUES
('Positive', 3), ('Stable', 2), ('None', 2), ('Negative', 1), ('Watch negative', 0)
ON CONFLICT (outlook) DO UPDATE SET rank = EXCLUDED.rank;

DELETE FROM appetite_tiers WHERE methodology_version = 'v2.0.0-operating-reference';
INSERT INTO appetite_tiers (methodology_version, tier_name, sort_order, max_composite, requires_trend, description) VALUES
('v2.0.0-operating-reference', 'ExCo pre-approval', 1, 1.5, NULL,
 'Composite at or below the ExCo ceiling: pre-approval by ExCo before any commitment.'),
('v2.0.0-operating-reference', 'Enhanced monitoring', 2, 2.5, 'Deteriorating',
 'High risk and deteriorating: enhanced monitoring.'),
('v2.0.0-operating-reference', 'High risk - IC notification', 3, 2.5, NULL,
 'High risk: IC notification.'),
('v2.0.0-operating-reference', 'Standard', 4, 5.0, NULL,
 'Standard investment process.');

-- 9-11. Register data transcribed from the source workbook (SPEC.md §2-§7
-- dimension scores, FX volatility proxy, expropriation flags).
--
-- Generated by generate_register_seed.py (scratchpad, not part of the
-- repo) from references/Register30_Country_Risk_v3.xlsx - not hand-typed,
-- so every value is directly traceable to a workbook cell. Do not hand-
-- edit the values below; regenerate from the workbook instead.
--
-- Every row's justification/notes contains an explicit marker: this is
-- TRANSCRIBED FROM THE WORKBOOK, NOT COMPUTED OR RE-DERIVED BY THIS
-- SYSTEM, pending independent re-derivation once real ingestion (World
-- Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists.
-- This deliberately overrides SPEC.md's "do not use the workbook to
-- seed the database" rule for this one case, by instruction.
--
-- ON CONFLICT (id) DO NOTHING (not DO UPDATE): these are officer-entered-
-- style snapshots, not config - re-running this seed must not silently
-- clobber a real assessment/flag entered later through the app over one
-- of these placeholder rows. Deterministic uuid5 ids (not random) so
-- regenerating from the workbook produces the same ids and this stays
-- idempotent.
--
-- Note the deliberate divergence this creates for Burkina Faso/DR Congo/
-- Mali: expropriation_flags says true (workbook column M), but
-- compute_suggested_flag() will say "No" for all 27 countries, since no
-- expropriation_events rows are seeded here (the workbook gives event
-- date RANGES like "2024-25", not exact dates, and picking a specific
-- date would be inventing data). That's expected, correct behavior of
-- the suggest-then-confirm/override pattern from a prior session, not a
-- bug - it will show the "differs from computed suggestion" note for
-- exactly those 3 countries, with real sourced notes explaining why.

-- (Countries already inserted in section 1 above - this generated file
-- also produces a countries block, intentionally not duplicated here.)

-- 9. analyst_assessments: SOVEREIGN_RISK, REGULATORY_RISK,
-- TRANSFER_REPATRIATION (3 x 27 = 81 rows)
--
-- RESERVES_MONTHS_IMPORT REMOVED [2026-09-08, by instruction]. It was 27
-- workbook-transcribed rows dated 2026-06-01, seeded as a placeholder
-- until real ingestion existed - the note on every one of them said so.
-- Oxford Economics now supplies the series quarterly and observed, so the
-- transcription is superseded: keeping it would leave two different
-- answers for the same country (Tunisia 3.2 transcribed vs 4.61 observed
-- for 2026 Q1; Nigeria 11.2 vs 15.25), with the hand-typed one winning,
-- because v_effective_observations ranks an assessment above a
-- quantitative observation. That is the spreadsheet failure this project
-- exists to end.
--
-- An assessment is for "an analyst's original input where no source
-- exists" (SPEC.md, Terminology). A source exists now.
--
-- The DELETE below is required, not decorative: these rows carry
-- ON CONFLICT (id) DO NOTHING, so dropping the INSERTs alone would leave
-- all 27 sitting in any database that has already been seeded.
DELETE FROM analyst_assessments WHERE indicator_code = 'RESERVES_MONTHS_IMPORT';

INSERT INTO analyst_assessments (id, country_code, indicator_code, as_of_date, value, justification, analyst_id) VALUES
('d4ac7653-2f15-5608-9e20-e866f573169a', 'DZA', 'SOVEREIGN_RISK', '2026-06-01', 'NA', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('095bb56e-0cc1-50cd-9052-eb61bab633ad', 'DZA', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('a52ca4c4-55ab-5b79-8d19-ac8e9bc33ba1', 'DZA', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('efc88f66-6b16-54c9-ac52-e51364754c0b', 'BEN', 'SOVEREIGN_RISK', '2026-06-01', 'B+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('8bb77315-0561-5354-a69e-0129847b60cf', 'BEN', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('a8728d54-d521-53a9-be78-57f2224fb03b', 'BEN', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('37631367-7c3f-5a77-94da-87c27b583c2a', 'BWA', 'SOVEREIGN_RISK', '2026-06-01', 'BBB', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('79ff106d-10dd-504c-95b2-05b80b683238', 'BWA', 'REGULATORY_RISK', '2026-06-01', 'Low', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('c7cc5c73-dbc0-5cf0-808d-0352a273d11c', 'BWA', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('eda9df02-5837-5537-bb03-a7ecc91c3eb5', 'BFA', 'SOVEREIGN_RISK', '2026-06-01', 'CCC+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ed009bc3-7349-5986-bb64-31733345d0bf', 'BFA', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ae75757b-27b7-5e41-9eb3-1ffb24822a07', 'BFA', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('9ae67557-a5c0-5b96-b216-9e121a6647ed', 'CMR', 'SOVEREIGN_RISK', '2026-06-01', 'CCC+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('c56c84f5-9bd6-56c8-94c4-79eaac6b79a2', 'CMR', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('79f74d35-cbb1-56d0-848d-6c490f00265b', 'CMR', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('918cdb8a-938e-50dc-99a5-8581e831c7a5', 'CIV', 'SOVEREIGN_RISK', '2026-06-01', 'BB-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('099f6ccc-2c16-56c2-9ce2-86bda35717e8', 'CIV', 'REGULATORY_RISK', '2026-06-01', 'Moderate', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('182af375-963b-5796-a395-6ad6c13e2417', 'CIV', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('910da5ed-5961-5611-b96c-4e3e6da7934d', 'COD', 'SOVEREIGN_RISK', '2026-06-01', 'B-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('604eb276-29a5-525c-ac04-5a7293f0bae0', 'COD', 'REGULATORY_RISK', '2026-06-01', 'Very High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d5d4675f-02ff-55d4-9f87-f423e0c7e964', 'COD', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('1cc1a339-8f89-582d-a8f7-250895f5cb6d', 'EGY', 'SOVEREIGN_RISK', '2026-06-01', 'CCC+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d2d9dc9d-5d3f-5ac8-84e6-641719c708d4', 'EGY', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('da870745-170e-5415-9e12-8cfc9cdafec2', 'EGY', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ccede3cf-6a49-54f3-94b3-e910d8a39ba6', 'ETH', 'SOVEREIGN_RISK', '2026-06-01', 'SD', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('0922deaa-89ef-5578-8ed9-4f9ab961b993', 'ETH', 'REGULATORY_RISK', '2026-06-01', 'Very High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('55c1335c-7df6-5fc2-89dd-cad57d3032e5', 'ETH', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ecf1670d-af7d-52cd-8f06-16b87d8b9c6c', 'GHA', 'SOVEREIGN_RISK', '2026-06-01', 'CCC+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('c285f42f-e901-5f08-9b0e-d39f6caa6607', 'GHA', 'REGULATORY_RISK', '2026-06-01', 'Moderate', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('c07de674-6c7f-59be-ba12-5b8dc6fc264f', 'GHA', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('fcd87435-039d-58a4-9418-e81a1f9ac1ca', 'KEN', 'SOVEREIGN_RISK', '2026-06-01', 'B-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('1687f6c3-02fc-5e03-a7ad-322aa4d16c48', 'KEN', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('93c2155b-5ca6-5961-af2d-551669ca1778', 'KEN', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('a4d69527-517f-5ac9-a8f6-4c84b828ac1c', 'MDG', 'SOVEREIGN_RISK', '2026-06-01', 'B-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('b2e1a63f-fe7d-5a6b-acfc-0c4e5baa68ee', 'MDG', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('0ba44824-a25b-5cee-9efa-3f68e4cb3729', 'MDG', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('3d2ba47a-9902-5366-a46b-607370f8f214', 'MLI', 'SOVEREIGN_RISK', '2026-06-01', 'CCC', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('5298d55f-0265-546b-9168-1e365f1722df', 'MLI', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('258863ef-725a-553a-bbe0-5a4052bdc39a', 'MLI', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('1631920b-cb1b-5aa5-94b2-392f6f9f5948', 'MUS', 'SOVEREIGN_RISK', '2026-06-01', 'BBB-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('cbde3fa9-9e36-5e48-8c4b-b75d82c98fcb', 'MUS', 'REGULATORY_RISK', '2026-06-01', 'Low', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('c139ddbf-6d59-56d0-9321-9d330bd2c8b5', 'MUS', 'TRANSFER_REPATRIATION', '2026-06-01', '5', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('413b8b5c-70db-5fec-9f80-b231e97f0884', 'MAR', 'SOVEREIGN_RISK', '2026-06-01', 'BB+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('7923c439-dc34-52aa-ab13-447a1378c323', 'MAR', 'REGULATORY_RISK', '2026-06-01', 'Moderate', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('2c2be510-6a14-5c40-addd-30567787d427', 'MAR', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('a56c8d4c-aff5-5108-8727-f148eb7cd854', 'MOZ', 'SOVEREIGN_RISK', '2026-06-01', 'CCC', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('762f08ad-9d3f-5e86-ac76-7e2b058bac7a', 'MOZ', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('b468a653-6425-55e0-aa38-629ddd3087bd', 'MOZ', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d84b8316-ffce-545c-90c7-9a3bceedba1a', 'NAM', 'SOVEREIGN_RISK', '2026-06-01', 'BB-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('0a7ffd75-08f4-504b-93cb-1f0dc862832a', 'NAM', 'REGULATORY_RISK', '2026-06-01', 'Moderate', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('8ebd0476-c861-5ae0-9458-d5965a1725f9', 'NAM', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('467ebdaf-1c6e-585e-8dc2-fd50a29676a1', 'NGA', 'SOVEREIGN_RISK', '2026-06-01', 'B-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('40de5d52-a9f5-522c-9bd7-d87d4afd30f1', 'NGA', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d06ed8ef-ac0d-523f-8bdb-d776012eb0a5', 'NGA', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('35aa9a78-5c90-5f46-a41f-49e4ea20e71e', 'RWA', 'SOVEREIGN_RISK', '2026-06-01', 'B', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ad6f28f5-d322-58e4-862d-00d5a1a0f2a6', 'RWA', 'REGULATORY_RISK', '2026-06-01', 'Moderate', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('2645777a-cdc6-5627-9aa6-de16d8cdcd43', 'RWA', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('c8f5e2e5-d22a-5ef3-90bd-697c7f109bc8', 'SEN', 'SOVEREIGN_RISK', '2026-06-01', 'CCC+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ee795eaa-01bc-533b-be44-27808c5a26e5', 'SEN', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d4676e06-483a-5f3d-a076-e9886027fd29', 'SEN', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('33c94785-dec1-516f-8077-d0b5efeed308', 'ZAF', 'SOVEREIGN_RISK', '2026-06-01', 'BB', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('b69fc957-b98b-5e99-b96f-2336e06c240e', 'ZAF', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ad36e613-18ec-5006-a53d-aea3ee3bd7d5', 'ZAF', 'TRANSFER_REPATRIATION', '2026-06-01', '4', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('fdd83044-8901-51ef-a6f8-979aa2f1be1c', 'TZA', 'SOVEREIGN_RISK', '2026-06-01', 'B+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('16005500-73d8-57e9-8c3c-5f4ecceaf65a', 'TZA', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('79a9f7c9-dbd0-58cb-bb76-9bb6f9dd9fc3', 'TZA', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d8b17b3e-c625-5d37-a5e5-5ea96e74fadd', 'TGO', 'SOVEREIGN_RISK', '2026-06-01', 'B-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('e294e7ac-acd7-51d6-8796-07f288e83f54', 'TGO', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('31f2a809-cede-5fca-ae13-858f97ea2b00', 'TGO', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('06a1a7b8-4fbd-5d53-94ef-657eb4122638', 'TUN', 'SOVEREIGN_RISK', '2026-06-01', 'CCC+', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('97ae10cf-2e21-547a-b3e1-3ebd9c9a6c45', 'TUN', 'REGULATORY_RISK', '2026-06-01', 'High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('53f77ee3-6f64-5eff-b48e-a8d490003ef7', 'TUN', 'TRANSFER_REPATRIATION', '2026-06-01', '2', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('17c1db77-a424-5adf-80fc-e37f198b5893', 'UGA', 'SOVEREIGN_RISK', '2026-06-01', 'B-', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('d65559ae-b5eb-5640-a84e-8ee01b7112ff', 'UGA', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('ba1e5f77-b87d-5485-aaf9-eda29c5121e5', 'UGA', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('04f17f21-61c8-5f4c-b612-b4ce73011939', 'ZMB', 'SOVEREIGN_RISK', '2026-06-01', 'CCC', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('33d0be53-2718-5b83-9557-5fbb01f1d828', 'ZMB', 'REGULATORY_RISK', '2026-06-01', 'Elevated', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('aa6bece1-ba0b-5c30-9333-af7feaffca39', 'ZMB', 'TRANSFER_REPATRIATION', '2026-06-01', '3', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('4df65ab6-decf-5dbe-b077-7f76a2fac8a5', 'ZWE', 'SOVEREIGN_RISK', '2026-06-01', 'NA', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('fac079a2-15d1-5a0f-b804-863daa912fc4', 'ZWE', 'REGULATORY_RISK', '2026-06-01', 'Very High', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000'),
('60b505cd-cfdb-5db4-84ad-239621eafa97', 'ZWE', 'TRANSFER_REPATRIATION', '2026-06-01', '1', 'Transcribed from Register30_Country_Risk_v3.xlsx ("Country Scores" tab), as of 2026-06-01. NOT computed or re-derived by this system - pending independent re-derivation once real ingestion (World Bank WGI, Oxford Economics FX/reserves, agency rating feed) exists. See the source workbook note in the project specification.', '00000000-0000-0000-0000-000000000000')
ON CONFLICT (id) DO NOTHING;

-- 10. fx_convertibility_regimes: volatility proxy (27 rows)
INSERT INTO fx_convertibility_regimes (id, country_code, classification, valid_from, valid_to, created_by) VALUES
('2623ed3a-402b-5dae-81c3-be1f5a4dd770', 'DZA', 'High', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('6f8392c1-3894-544c-9bb4-1dfeb3980a23', 'BEN', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('313dd048-ea39-5897-96fb-522e38730e15', 'BWA', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('de35e743-cf27-525c-9d74-37c67e6b41b4', 'BFA', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('fe1f2dab-5033-5c3d-9664-4159fe71f2a3', 'CMR', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('fee11d1a-f0fb-52fa-9aa8-af6dac9b8a41', 'CIV', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('12672e3f-f116-5f6e-a790-37deff320319', 'COD', 'Medium-High', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('d704e4f5-6aca-5012-8e09-5704eddbb7e2', 'EGY', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('d530276c-e116-5edd-b28a-846964382de1', 'ETH', 'High', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('d3c16ff4-b196-57fd-b44b-1cd7bc5599a7', 'GHA', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('0c2ee6b1-a0b4-5d1f-ad17-56e5de9e2541', 'KEN', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('b399dc8c-c1b4-549d-9acb-9965cb5d3848', 'MDG', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('78b26418-2683-5a97-83b1-18c9543bdb4a', 'MLI', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('63b6ff82-2d20-5ea4-971e-675cf7aadf85', 'MUS', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('9ac12f12-ad70-56a9-b47a-241603b286b6', 'MAR', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('b52ca0b3-b432-5f4e-b1fb-9b0b920293f7', 'MOZ', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('251e1d52-c41c-5cf1-bea7-cc6b2f70c42d', 'NAM', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('02aaefbf-e322-58e3-a47d-2ae272d5a227', 'NGA', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('0b8f3810-1652-5f2c-b53b-b7debbf614f5', 'RWA', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('d22b0b47-bf0d-5a4b-a209-705d47d0ae96', 'SEN', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('03a5076a-81e4-5a1c-b34f-fd13d70027b2', 'ZAF', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('67a1f707-0604-5283-9327-0ac220837cc4', 'TZA', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('2e33aec2-5754-5705-92c8-861872a1338c', 'TGO', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('f4440493-68fe-5c5f-a0a9-52f55e8eb83d', 'TUN', 'Medium-High', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('96906d87-7e2a-50d9-a895-92384545ce4e', 'UGA', 'Low', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('c7e55399-cf9c-5035-884a-d0b7e64dd69f', 'ZMB', 'Medium', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000'),
('923663e8-d529-5636-b878-36ce5c39d474', 'ZWE', 'High', '2026-06-01', NULL, '00000000-0000-0000-0000-000000000000')
ON CONFLICT (id) DO NOTHING;

-- 11. expropriation_flags - REMOVED 2026-09-17 by instruction ("remove all
-- expropriation"). The 27 flags transcribed from the old workbook used to be
-- seeded here. Expropriation now starts empty and is recorded only from real,
-- sourced precedents (Operating Reference rule 5). On databases that already
-- held them they were VOIDED, not deleted - undo voids, it never deletes - so
-- the audit trail still shows what the workbook asserted.

-- Source health [2026-12-12] - backend/source_health.py, the audit page's
-- "Source health" panel. UPDATE rather than the INSERTs above, because those
-- are ON CONFLICT DO NOTHING and would never reach an existing database.
--
-- refresh_expected_days: a source whose last SUCCESSFUL run is older than this
-- is shown OVERDUE. 45 for anything published daily, monthly or quarterly - a
-- refresh at least every six weeks keeps a quarter's last calculation current;
-- 120 for the annual series, which a monthly refresh would not move.
UPDATE data_sources SET refresh_expected_days = 45
 WHERE code IN ('FRANKFURTER', 'IMF_IL', 'IMF_ER', 'OXFORD_ECONOMICS', 'FRED',
                'TRADING_ECONOMICS', 'TRADING_ECONOMICS_MACRO', 'WIKIPEDIA');
UPDATE data_sources SET refresh_expected_days = 120
 WHERE code IN ('WORLD_BANK', 'WORLD_BANK_WGI', 'IMF_DATAMAPPER');
-- Links rot slowly; once a quarter is enough to catch it within the quarter.
UPDATE data_sources SET refresh_expected_days = 90 WHERE code = 'SOURCE_LINK_CHECK';
-- refresh_every_days: how often the background refresh runs a source when the
-- dashboard is opened [user, 2026-12-15]. Ratings and exchange rates can move any
-- day; the weekly group publishes monthly or quarterly; the monthly group is annual.
UPDATE data_sources SET refresh_every_days = 1
 WHERE code IN ('TRADING_ECONOMICS', 'WIKIPEDIA', 'FRANKFURTER');
UPDATE data_sources SET refresh_every_days = 7
 WHERE code IN ('OXFORD_ECONOMICS', 'FRED', 'IMF_IL', 'IMF_ER', 'TRADING_ECONOMICS_MACRO');
UPDATE data_sources SET refresh_every_days = 30
 WHERE code IN ('WORLD_BANK', 'WORLD_BANK_WGI', 'IMF_DATAMAPPER');
-- retired_on: the source is gone and is no longer run. Its observations stay.
--   THEGLOBALECONOMY: every rating page answers HTTP 410 Gone since 2026-12.
--   WORLD_BANK_WGI_GLOBAL: the percentile experiment removed on 2026-09-17
--   (SPEC.md, "Governance is scored on the ABSOLUTE WGI score").
UPDATE data_sources SET retired_on = '2026-12-12' WHERE code = 'THEGLOBALECONOMY';
UPDATE data_sources SET retired_on = '2026-09-17' WHERE code = 'WORLD_BANK_WGI_GLOBAL';

-- Signal severity [2026-12-12] - backend/severity.py. Reserve cover crossing 3
-- months of imports, either way, is Critical: the IMF's long-standing rule of
-- thumb (the IMF itself notes it is too lenient for pegged regimes). The WGI
-- scores are called real only when the World Bank's 90% intervals do not
-- overlap; everything else uses the robust "twice the normal move" test.
UPDATE signal_rules SET critical_level = 3
 WHERE indicator_code IN ('RESERVES_MONTHS_IMPORT', 'RESERVES_MONTHS_IMPORT_GS',
                          'RESERVES_MONTHS_IMPORT_WDI', 'RESERVES_MONTHS_IMPORT_IMF');
UPDATE signal_rules SET significance_test = 'WGI_INTERVAL'
 WHERE band_indicator = 'WGI_GOVERNANCE_SCORE';

-- The scoring catalogue [2026-12-12] - docs/configuration_panel.md. Default
-- weights are the Operating Reference's EQUIVALENT weights in basis points:
-- 0.25 per dimension, so 1250 for each of the two inputs of I, J and L, 625 for
-- each depreciation (they share J's currency half), 2500 for K. The default
-- itself stays the formula (round-downs included); these are the panel's
-- starting point. The expropriation flag is not here: it is a cap, not a weight.
INSERT INTO scoring_indicators
    (score_key, label, dimension, band_table, default_weight_bp, eligible, sort_order, note) VALUES
('sovereign_rating', 'Sovereign rating (weakest current; else IMF debt-distress rating)', 'I', 'SOVEREIGN_RISK', 1250, 1, 10,
 'One indicator: the rating and its LIC-DSA substitute are a single input. In a custom configuration a market with neither is missing it.'),
('political_stability', 'Political stability (WGI)', 'I', 'WGI_GOVERNANCE_SCORE', 1250, 1, 20, NULL),
('voice_accountability', 'Voice and accountability (WGI)', 'I', 'WGI_GOVERNANCE_SCORE', 0, 1, 25,
 'Not in the default. The World Bank warns its six dimensions share sources - weighting several counts the same evidence more than once.'),
('reserve_cover', 'Reserve cover, months of imports (resolved)', 'J', 'RESERVES_MONTHS_IMPORT', 1250, 1, 30,
 'One resolved figure. The individual sources measure different things and are not offered separately.'),
('depreciation_3m', 'Worst 3-month depreciation', 'J', 'FX_DEPRECIATION_3M', 625, 1, 40, NULL),
('depreciation_36m', '36-month depreciation', 'J', 'FX_DEPRECIATION_36M', 625, 1, 50, NULL),
('fx_volatility_12m', 'FX volatility, last 12 months (DRAFT bands)', 'J', 'FX_VOLATILITY', 0, 1, 55,
 'Not in the default. Measured over the window in Rules used below; its bands are a draft awaiting the risk function''s confirmation.'),
('repatriation', 'Convertibility & transfer (repatriation assessment)', 'K', 'REPATRIATION_RAW_TOTAL', 2500, 1, 60, NULL),
('regulatory_quality', 'Regulatory quality (WGI)', 'L', 'WGI_GOVERNANCE_SCORE', 1250, 1, 70, NULL),
('rule_of_law', 'Rule of law (WGI)', 'L', 'WGI_GOVERNANCE_SCORE', 1250, 1, 80, NULL),
('government_effectiveness', 'Government effectiveness (WGI)', 'L', 'WGI_GOVERNANCE_SCORE', 0, 1, 85,
 'Not in the default. Shares sources with the other WGI dimensions.'),
('control_of_corruption', 'Control of corruption (WGI)', 'L', 'WGI_GOVERNANCE_SCORE', 0, 1, 90,
 'Not in the default. Shares sources with the other WGI dimensions.'),
('gdp_growth', 'GDP growth', 'J', NULL, 0, 0, 100,
 'No confirmed 1-5 bands: its band table belongs to the retired v1 methodology.'),
('inflation', 'Inflation', 'J', NULL, 0, 0, 110,
 'No confirmed 1-5 bands: its band table belongs to the retired v1 methodology.')
ON CONFLICT (score_key) DO UPDATE SET
    label = EXCLUDED.label, dimension = EXCLUDED.dimension, band_table = EXCLUDED.band_table,
    default_weight_bp = EXCLUDED.default_weight_bp, eligible = EXCLUDED.eligible,
    sort_order = EXCLUDED.sort_order, note = EXCLUDED.note;

-- Alert concepts [2026-12-12]: one row per market per concept on Signals, the
-- scored figure first and the other sources as corroboration.
UPDATE signal_rules SET concept = 'RESERVE_COVER'
 WHERE indicator_code IN ('RESERVES_MONTHS_IMPORT', 'RESERVES_MONTHS_IMPORT_GS',
                          'RESERVES_MONTHS_IMPORT_WDI', 'RESERVES_MONTHS_IMPORT_IMF');
UPDATE signal_rules SET concept = 'RESERVE_STOCK'
 WHERE indicator_code IN ('RESERVES_FX_USD', 'RESERVES_FX_REPORTED');
UPDATE signal_rules SET concept = 'OXFORD_SOVEREIGN'
 WHERE indicator_code IN ('SOVEREIGN_RATING_CREDR', 'SOVEREIGN_RATING_EPRE');

-- Declared pegs [2026-12-12]: the currencies whose flat rate IS the policy, so
-- a rate that did not move is a measurement, not a warning. Every other flat
-- rate is reviewed (FX_STABILISED_BAND_PCT; backend/scoring/administered.py).
INSERT INTO fx_declared_pegs (currency, anchor, note) VALUES
('XOF', 'EUR', 'CFA franc (WAEMU), fixed parity to the euro'),
('XAF', 'EUR', 'CFA franc (CEMAC), fixed parity to the euro'),
('KMF', 'EUR', 'Comorian franc, fixed parity to the euro'),
('CVE', 'EUR', 'Cabo Verde escudo, fixed parity to the euro'),
('STN', 'EUR', 'Sao Tome dobra, fixed parity to the euro'),
('LSL', 'ZAR', 'Lesotho loti, at par with the rand (Common Monetary Area)'),
('NAD', 'ZAR', 'Namibian dollar, at par with the rand (Common Monetary Area)'),
('SZL', 'ZAR', 'Eswatini lilangeni, at par with the rand (Common Monetary Area)'),
('DJF', 'USD', 'Djibouti franc, currency board to the US dollar'),
('ERN', 'USD', 'Eritrean nakfa, official peg to the US dollar')
ON CONFLICT (currency) DO UPDATE SET anchor = EXCLUDED.anchor, note = EXCLUDED.note;

-- The analyst's review of a withheld currency score [2026-12-12]: 'CONFIRMED'
-- (the official rate is genuinely stable - score it as measured) or a score
-- 1-5 entered from a sourced market rate. In analyst_assessments, so it is
-- dated, justified and undoable in Old Edits.
INSERT INTO indicator_definitions (code, name, category) VALUES
('CURRENCY_RATE_REVIEW', 'Currency - review of a rate that did not move (possibly administered)', 'Financial')
ON CONFLICT (code) DO NOTHING;
