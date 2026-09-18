import datetime
from typing import Dict, Any, List, Optional, Tuple
from backend.db import get_db_connection

class ScoringEngine:
    """
    Indicator-agnostic scoring engine.
    Calculates composite risk scores for countries based on a versioned methodology,
    supporting numerical/categorical bands, LOCF lookbacks, and structured table derivations.
    """

    def __init__(self, methodology_version: str):
        self.methodology_version = methodology_version

    def get_methodology_configs(self, conn) -> List[Dict[str, Any]]:
        """
        Retrieves the weight, lookback, and imputation rules for all indicators in this methodology.
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, indicator_code, weight, lookback_window_days, imputation_strategy
                FROM methodology_indicator_configs
                WHERE methodology_version = ?;
                """,
                (self.methodology_version,)
            )
            columns = [desc[0] for desc in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]

    def get_indicator_bands(self, conn, config_id: str) -> List[Dict[str, Any]]:
        """
        Retrieves the lookup bands for a specific methodology indicator configuration.
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT lower_bound, upper_bound, input_value_exact, score
                FROM methodology_indicator_bands
                WHERE indicator_config_id = ?;
                """,
                (config_id,)
            )
            columns = [desc[0] for desc in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]

    def derive_fx_convertibility_value(self, conn, country_code: str, as_of_date: datetime.date) -> Tuple[Optional[str], Optional[str]]:
        """
        Derives raw convertibility classification from fx_convertibility_regimes.
        Returns (classification_string, regime_id_string) or (None, None).
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, classification 
                FROM fx_convertibility_regimes
                WHERE country_code = ? 
                  AND valid_from <= ? 
                  AND (valid_to IS NULL OR valid_to >= ?)
                ORDER BY created_at DESC
                LIMIT 1;
                """,
                (country_code, as_of_date, as_of_date)
            )
            row = cur.fetchone()
            if row:
                return str(row[1]), str(row[0])
            return None, None

    def derive_expropriation_value(self, conn, country_code: str, as_of_date: datetime.date) -> Tuple[str, Optional[str]]:
        """
        Derives expropriation risk classification from expropriation_events history.
        We look at events occurring on or before as_of_date.
        We select the event with the worst compensation status: NONE > DISPUTED > PARTIAL > FULL.
        Returns (status_string, event_id_string).
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, compensation_status
                FROM expropriation_events
                WHERE country_code = ? 
                  AND event_date <= ?
                ORDER BY 
                  CASE compensation_status
                    WHEN 'NONE' THEN 1
                    WHEN 'DISPUTED' THEN 2
                    WHEN 'PARTIAL' THEN 3
                    WHEN 'FULL' THEN 4
                    ELSE 5
                  END ASC,
                  event_date DESC
                LIMIT 1;
                """,
                (country_code, as_of_date)
            )
            row = cur.fetchone()
            if row:
                return str(row[1]), str(row[0])
            return "SAFE", None

    def resolve_effective_value(
        self, conn, country_code: str, indicator_code: str, target_date: datetime.date
    ) -> Dict[str, Any]:
        """
        Resolves the raw input value for a country, indicator, and date.
        Returns a dict containing:
          - value: float or str (the raw value)
          - date_used: date
          - is_imputed: bool
          - imputation_applied: str
          - quantitative_id: UUID or None
          - assessment_id: UUID or None
          - override_id: UUID or None
        """
        # Special-case structured indicators
        if indicator_code == "FX_CONVERTIBILITY_RISK":
            val, regime_id = self.derive_fx_convertibility_value(conn, country_code, target_date)
            if val is not None:
                return {
                    "value": val,
                    "date_used": target_date,
                    "is_imputed": False,
                    "imputation_applied": None,
                    "quantitative_id": None,
                    "assessment_id": None,
                    "override_id": None,
                    "regime_id": regime_id
                }
            return {"value": None}

        if indicator_code == "EXPROPRIATION_RISK":
            val, event_id = self.derive_expropriation_value(conn, country_code, target_date)
            return {
                "value": val,
                "date_used": target_date,
                "is_imputed": False,
                "imputation_applied": None,
                "quantitative_id": None,
                "assessment_id": None,
                "override_id": None,
                "event_id": event_id
            }

        # Standard check on exact date in effective observations view
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT effective_value, active_override_id, active_assessment_id, active_quantitative_observation_id, source_type
                FROM v_effective_observations
                WHERE country_code = ? AND indicator_code = ? AND as_of_date = ?;
                """,
                (country_code, indicator_code, target_date)
            )
            row = cur.fetchone()
            
            if row and row[0] is not None:
                # NOTE: effective_value is TEXT at the DB level (see
                # v_effective_observations) because it must support both
                # numeric indicators (GDP_GROWTH, INFLATION) and categorical
                # ones (REGULATORY_RISK, TRANSFER_REPATRIATION). We pass the
                # raw string through untouched here and let
                # map_value_to_score() decide whether to treat it as a
                # number or a category label - forcing float() on it here
                # would crash on categorical ratings like 'BBB'.
                return {
                    "value": row[0],
                    "date_used": target_date,
                    "is_imputed": False,
                    "imputation_applied": None,
                    "override_id": row[1],
                    "assessment_id": row[2],
                    "quantitative_id": row[3]
                }
                
        return {"value": None}

    def resolve_with_imputation(
        self, conn, country_code: str, indicator_code: str, target_date: datetime.date, config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Wrapper to resolve values, applying LOCF lookbacks or raising errors for STRICT missing data.
        """
        res = self.resolve_effective_value(conn, country_code, indicator_code, target_date)
        if res.get("value") is not None:
            return res

        strategy = config["imputation_strategy"]
        lookback_days = config["lookback_window_days"]

        if strategy == "LOCF":
            # Search backward in time
            start_search = target_date - datetime.timedelta(days=lookback_days)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT as_of_date
                    FROM v_effective_observations
                    WHERE country_code = ? 
                      AND indicator_code = ? 
                      AND as_of_date >= ? 
                      AND as_of_date < ?
                      AND effective_value IS NOT NULL
                    ORDER BY as_of_date DESC
                    LIMIT 1;
                    """,
                    (country_code, indicator_code, start_search, target_date)
                )
                row = cur.fetchone()
                if row:
                    # SQLite has no date type - as_of_date comes back as an
                    # ISO string. Parse it so date_used stays a real date
                    # for callers, and so .isoformat() below still works.
                    historical_date = datetime.date.fromisoformat(row[0])
                    # Retrieve that specific historical value
                    hist_res = self.resolve_effective_value(conn, country_code, indicator_code, historical_date)
                    hist_res["is_imputed"] = True
                    hist_res["imputation_applied"] = f"LOCF (Lookback from {historical_date.isoformat()})"
                    return hist_res

        # If not found or strategy STRICT, raise value error
        raise ValueError(
            f"Missing required indicator '{indicator_code}' for country '{country_code}' "
            f"on as_of_date '{target_date}' (Strategy: {strategy}, Lookback: {lookback_days} days)."
        )

    def map_value_to_score(self, value: Any, bands: List[Dict[str, Any]], indicator_code: str) -> float:
        """
        Maps a raw input value (numeric or string) to a score (1 to 5) based on bands.
        """
        # Attempt to interpret value as a number for range-based matching
        numeric_value = None
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            pass

        for band in bands:
            # 1. Exact string match (categorical)
            if band["input_value_exact"] is not None:
                if str(value).strip().upper() == str(band["input_value_exact"]).strip().upper():
                    return float(band["score"])
            
            # 2. Numerical range match
            elif numeric_value is not None and (band["lower_bound"] is not None or band["upper_bound"] is not None):
                l_bound = float(band["lower_bound"]) if band["lower_bound"] is not None else None
                u_bound = float(band["upper_bound"]) if band["upper_bound"] is not None else None
                
                # Check range inclusion: inclusive on both ends [lower_bound, upper_bound]
                fits_lower = (l_bound is None or numeric_value >= l_bound)
                fits_upper = (u_bound is None or numeric_value <= u_bound)
                
                if fits_lower and fits_upper:
                    return float(band["score"])

        raise ValueError(
            f"Indicator '{indicator_code}' value '{value}' (type: {type(value).__name__}) "
            f"does not match any configured scoring bands."
        )

    def calculate_country_score(self, conn, country_code: str, as_of_date: datetime.date) -> str:
        """
        Computes composite score for a single country and stores results.
        Returns the UUID score ID.
        """
        configs = self.get_methodology_configs(conn)
        if not configs:
            raise ValueError(f"No indicator configurations found for methodology version '{self.methodology_version}'")

        inputs_to_save = []
        weighted_score_sum = 0.0
        weight_sum = 0.0

        for config in configs:
            indicator_code = config["indicator_code"]
            weight = float(config["weight"])
            
            # 1. Resolve raw input
            resolved = self.resolve_with_imputation(conn, country_code, indicator_code, as_of_date, config)
            
            # 2. Map to score using bands
            bands = self.get_indicator_bands(conn, config["id"])
            score = self.map_value_to_score(resolved["value"], bands, indicator_code)
            
            # 3. Sum weights
            weighted_score_sum += score * weight
            weight_sum += weight
            
            inputs_to_save.append({
                "quantitative_observation_id": resolved.get("quantitative_id"),
                "analyst_assessment_id": resolved.get("assessment_id"),
                "analyst_override_id": resolved.get("override_id"),
                "weight_applied": weight,
                "normalized_value": score,
                "raw_value": resolved["value"],
                "is_imputed": resolved.get("is_imputed", False),
                "imputation_applied": resolved.get("imputation_applied")
            })

        # Calculate final weighted average
        if weight_sum == 0:
            raise ValueError("Total weights sum to zero. Cannot calculate composite score.")
            
        final_score = weighted_score_sum / weight_sum
        # Ensure result fits in the SPEC.md §1 1-5 boundary (5 = best/lowest risk)
        final_score = max(1.0, min(5.0, final_score))
        # SPEC.md §6: "composite... one decimal." Previously left unrounded,
        # which is more than cosmetic: an unrounded composite (e.g.
        # 3.24985) can land inside a genuine gap between tier_thresholds
        # ranges (1.5-1.6, 2.5-2.6, 3.4-3.5, 4.4-4.5 all match no tier) -
        # impossible once the composite is actually rounded to tenths, per
        # SPEC's own tier table boundaries.
        final_score = round(final_score, 1)

        with conn.cursor() as cur:
            # Create composite_scores record
            cur.execute(
                """
                INSERT INTO composite_scores (country_code, as_of_date, methodology_version, overall_score)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (country_code, as_of_date, methodology_version)
                DO UPDATE SET overall_score = EXCLUDED.overall_score,
                              calculated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                RETURNING id;
                """,
                (country_code, as_of_date, self.methodology_version, final_score)
            )
            score_id = cur.fetchone()[0]

            # Clear any stale inputs
            cur.execute("DELETE FROM composite_score_inputs WHERE composite_score_id = ?;", (score_id,))

            # Save inputs
            for inp in inputs_to_save:
                cur.execute(
                    """
                    INSERT INTO composite_score_inputs (
                        composite_score_id,
                        quantitative_observation_id,
                        analyst_assessment_id,
                        analyst_override_id,
                        weight_applied,
                        normalized_value,
                        raw_value,
                        is_imputed,
                        imputation_applied
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        score_id,
                        inp["quantitative_observation_id"],
                        inp["analyst_assessment_id"],
                        inp["analyst_override_id"],
                        inp["weight_applied"],
                        inp["normalized_value"],
                        str(inp["raw_value"]), # safe string representation for raw_value TEXT column
                        inp["is_imputed"],
                        inp["imputation_applied"]
                    )
                )

        return score_id

    def calculate_all(self, as_of_date: datetime.date) -> List[str]:
        """
        Runs scoring calculations for all active countries.
        """
        conn = get_db_connection()
        score_ids = []
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT iso_code FROM countries;")
                countries = [row[0] for row in cur.fetchall()]
                
            for country_code in countries:
                try:
                    score_id = self.calculate_country_score(conn, country_code, as_of_date)
                    score_ids.append(score_id)
                except Exception as e:
                    print(f"Skipping scoring for {country_code} on {as_of_date}: {e}")
            conn.commit()
            return score_ids
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Operating Reference v1.0 [2026-09-17, step 6]
#
# The composite is no longer a weighted average of banded inputs, so it does
# not go through ScoringEngine above - that class stays for the v1.0.0-draft
# history and its tests. The four dimensions come from the gatherer the
# dashboard also uses, so what is stored is what the screen computes.

OPERATING_REFERENCE_VERSION = "v2.0.0-operating-reference"


def _dimension_text(letter, inputs):
    """raw_value for one composite_score_inputs row: what the score rests on."""
    c = inputs["components"]

    def part(name, d):
        if not d or d.get("value") is None:
            return f"{name} missing"
        return f"{name} {d['value']:.2f} ({d.get('as_of_date')}) scores {d.get('score')}"

    if letter == "I":
        r = c["rating"]
        rating = (f"rating {r['value']} [{r['basis']}] scores {r['score']}"
                  if r["score"] is not None
                  else "no rating - rule 2, political stability alone")
        return f"{rating}; " + part("political stability", c["political_stability"])
    if letter == "J":
        dep = c["depreciation"]
        dep_text = (f"worst 3m depreciation {dep['value']:.2f}% ({dep['source']}) "
                    f"scores {dep['score']}"
                    if dep["value"] is not None else "depreciation missing")
        return part("reserve cover", c["reserves"]) + "; " + dep_text
    if letter == "K":
        return (f"convertibility {c['convertibility']}, transfer {c['transfer']}, "
                f"entry registration {c['entry_registration']} ({c['k_as_of']})")
    return (part("regulatory quality", c["regulatory_quality"]) + "; "
            + part("rule of law", c["rule_of_law"]))


def calculate_operating_reference(as_of_date: datetime.date,
                                  methodology_version: str = OPERATING_REFERENCE_VERSION,
                                  conn=None) -> Dict[str, Any]:
    """Store every COMPLETE market's composite as of `as_of_date`.

    Returns {"stored": [iso...], "incomplete": {iso: [missing letters]}}.
    A market that was complete on an earlier run for the same date but is not
    now (an undone K judgement) has that date's composite removed: a stored
    composite must never outlive the inputs it was calculated from.
    """
    from backend.operating_reference_inputs import gather_all

    own = conn is None
    conn = conn or get_db_connection()
    stored, incomplete = [], {}
    day = as_of_date.isoformat()
    try:
        gathered = gather_all(conn, as_of_date)
        with conn.cursor() as cur:
            for iso, inputs in gathered.items():
                n = inputs["composite"]
                if n["value"] is None:
                    incomplete[iso] = n["missing"]
                    cur.execute(
                        "SELECT id FROM composite_scores WHERE country_code = ? "
                        "AND as_of_date = ? AND methodology_version = ?;",
                        (iso, day, methodology_version))
                    row = cur.fetchone()
                    if row:
                        cur.execute("DELETE FROM composite_score_inputs "
                                    "WHERE composite_score_id = ?;", (row[0],))
                        cur.execute("DELETE FROM composite_scores WHERE id = ?;", (row[0],))
                    continue
                cur.execute(
                    """
                    INSERT INTO composite_scores (country_code, as_of_date, methodology_version, overall_score)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT (country_code, as_of_date, methodology_version)
                    DO UPDATE SET overall_score = EXCLUDED.overall_score,
                                  calculated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    RETURNING id;
                    """,
                    (iso, day, methodology_version, n["value"]))
                score_id = cur.fetchone()[0]
                cur.execute("DELETE FROM composite_score_inputs WHERE composite_score_id = ?;",
                            (score_id,))
                # One row per dimension, equally weighted. The flag is not an
                # input - it caps - so its verdict is written on the last row.
                for letter in "IJKL":
                    text = _dimension_text(letter, inputs)
                    if letter == "L":
                        text += (f"; expropriation flag {inputs['components']['flag_validity']}"
                                 + (f", composite capped from {n['uncapped']}"
                                    if n["capped"] else ""))
                    cur.execute(
                        """
                        INSERT INTO composite_score_inputs
                            (composite_score_id, weight_applied, normalized_value, raw_value,
                             is_imputed, imputation_applied)
                        VALUES (?, 0.25, ?, ?, 0, ?);
                        """,
                        (score_id, float(inputs[letter]), text, f"DIMENSION_{letter}"))
                stored.append(iso)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if own:
            conn.close()
    return {"stored": stored, "incomplete": incomplete}


if __name__ == "__main__":
    # Calculate every country's composite for one date:
    #
    #     python -m backend.scoring.engine 2026-06-01
    #
    # With no date given, today. The scored inputs must have values for that
    # date - STRICT indicators need an exact match - so use the register's
    # review date: 2026-06-01 for the transcribed workbook snapshot.
    #
    # The methodology is the one the dashboard shows: the newest version that
    # has tier thresholds. A draft version (volatility bands, reserves gate)
    # cannot turn a composite into a band, so it is never picked.
    import sys

    as_of = (datetime.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1
             else datetime.date.today())
    _conn = get_db_connection()
    try:
        with _conn.cursor() as _cur:
            _cur.execute(
                """
                SELECT m.version FROM methodologies m
                WHERE EXISTS (SELECT 1 FROM tier_thresholds t
                              WHERE t.methodology_version = m.version)
                ORDER BY m.created_at DESC LIMIT 1;
                """
            )
            _row = _cur.fetchone()
    finally:
        _conn.close()
    if not _row:
        raise SystemExit("No scoring methodology found - run: python db/bootstrap.py")
    if _row[0] == OPERATING_REFERENCE_VERSION:
        _res = calculate_operating_reference(as_of, _row[0])
        print(f"Methodology {_row[0]}: {len(_res['stored'])} composite score(s) stored "
              f"as of {as_of}; {len(_res['incomplete'])} market(s) incomplete.")
    else:
        _ids = ScoringEngine(_row[0]).calculate_all(as_of)
        print(f"Methodology {_row[0]}: {len(_ids)} composite score(s) calculated "
              f"as of {as_of}.")
