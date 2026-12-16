from abc import ABC, abstractmethod
import datetime
import os
import traceback
from typing import Dict, Any, List, Optional

import httpx
import requests

from backend.db import get_db_connection

# How many unanswered requests in a row before a series is given up for this run.
UNREACHABLE_LIMIT = 3


def not_answering(error: Exception) -> bool:
    """Is the SOURCE down, as opposed to having nothing for this market?

    A timeout, a refused connection or a server error (HTTP 5xx). A 404 is about
    one market's page, and the next market must still be asked.
    """
    if isinstance(error, (httpx.TransportError, ConnectionError, TimeoutError,
                          requests.ConnectionError, requests.Timeout)):
        return True
    status = getattr(getattr(error, "response", None), "status_code", None)
    return isinstance(status, int) and status >= 500


def without_keys(text: Optional[str]) -> Optional[str]:
    """The text with any API key of ours blanked. The run log is shown on screen
    and travels with the database; no error message may carry a key into it."""
    if not text:
        return text
    for name, value in os.environ.items():
        if name.endswith("_API_KEY") and len(value) >= 8:
            text = text.replace(value, f"[{name}]")
    return text


def is_future_period(as_of_date: Optional[str],
                     today: Optional[datetime.date] = None) -> bool:
    """True when a period ENDS after today, so it cannot have been measured.

    `as_of_date` is a period END throughout this register - an annual value
    for 2026 is dated 2026-12-31, not 2026-01-01 - which is what makes this
    comparison meaningful. A source that dates periods to their start must
    convert before storing (see FredIngestor.period_end).

    An unparseable date is NOT claimed either way: the source's own flag
    stands rather than being overwritten by a guess.
    """
    if not as_of_date:
        return False
    today = today or datetime.date.today()
    try:
        ends = datetime.date.fromisoformat(str(as_of_date)[:10])
    except ValueError:
        return False
    return ends > today

class BaseIngestor(ABC):
    """
    Abstract Base Class for external API ingestors.
    Handles Ingestion Run auditing, database transactions, and execution logging.
    """

    def __init__(self, source_code: str):
        self.source_code = source_code

    def create_run(self, conn, status: str = "FAILED", raw_payload: str = None) -> str:
        """
        Inserts a new ingestion run log entry. Returns the UUID run ID.
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ingestion_runs (source_code, status, raw_payload_ref)
                VALUES (?, ?, ?)
                RETURNING id;
                """,
                (self.source_code, status, raw_payload)
            )
            run_id = cur.fetchone()[0]
            conn.commit()
            return run_id

    def update_run(self, conn, run_id: str, status: str, raw_payload: str = None):
        """
        Updates the state of an existing ingestion run.
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ingestion_runs
                SET status = ?, raw_payload_ref = COALESCE(?, raw_payload_ref)
                WHERE id = ?;
                """,
                (status, without_keys(raw_payload), run_id)
            )
            conn.commit()

    def get_indicator_mappings(self, conn) -> List[Dict[str, Any]]:
        """
        Queries source-indicator mappings for this ingestor source.
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, indicator_code, source_indicator_code, frequency, unit, source_params
                FROM source_indicator_mappings
                WHERE source_code = ?;
                """,
                (self.source_code,)
            )
            columns = [desc[0] for desc in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]

    def get_active_countries(self, conn) -> List[str]:
        """
        Queries the list of active country ISO codes.
        """
        with conn.cursor() as cur:
            cur.execute("SELECT iso_code FROM countries;")
            return [row[0] for row in cur.fetchall()]

    def run_sync(self):
        """
        Orchestrates the ingestion sequence.
        Queries active countries and indicators, calls fetch_and_parse, and commits transactions.
        """
        conn = get_db_connection()
        # RUNNING, not FAILED.
        #
        # This used to insert FAILED and flip to SUCCESS at the end, so that
        # a process which died mid-run left a row that did not claim
        # success. That property is worth keeping - but it made a run IN
        # PROGRESS indistinguishable from one that had genuinely failed, and
        # the dashboard duly reported a healthy World Bank fetch as FAILED
        # while it was still fetching.
        #
        # RUNNING keeps the crash-safety and adds the distinction: a run that
        # dies leaves RUNNING, which the audit page reports as interrupted
        # once it is stale. Nothing silently reads as success.
        run_id = self.create_run(conn, "RUNNING", None)
        raw_responses = []

        try:
            mappings = self.get_indicator_mappings(conn)
            countries = self.get_active_countries(conn)
            
            if not mappings:
                print(f"No source mappings found for data source {self.source_code}. Skipping.")
                self.update_run(conn, run_id, "SUCCESS", "No mappings configured.")
                return

            total_inserted = 0
            attempts = 0
            failures = 0
            for mapping in mappings:
                unreachable = 0
                for country_code in countries:
                    # A source that has stopped answering is not asked again for
                    # every remaining market: at a five-minute timeout that is
                    # hours, and the background refresh waits for its turn behind
                    # it [2026-12-15]. The next series still gets its chance.
                    if unreachable >= UNREACHABLE_LIMIT:
                        note = (f"Mapping: {mapping['indicator_code']}: no answer "
                                f"{unreachable} times in a row; the remaining markets "
                                "were not asked.")
                        raw_responses.append(note)
                        print(note)
                        break
                    attempts += 1
                    try:
                        # Fetch and parse implementation from child class
                        observations, raw_payload = self.fetch_and_parse(country_code, mapping)
                        
                        if raw_payload:
                            raw_responses.append(f"Mapping: {mapping['indicator_code']}, Country: {country_code}\nPayload:\n{raw_payload}")
                        
                        if observations:
                            with conn.cursor() as cur:
                                for obs in observations:
                                    cur.execute(
                                        """
                                        INSERT INTO quantitative_observations 
                                        (source_indicator_mapping_id, country_code, as_of_date, value, source_vintage, is_forecast, ingestion_run_id, unit, frequency)
                                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                        ON CONFLICT (source_indicator_mapping_id, country_code, as_of_date, source_vintage, ingestion_run_id) 
                                        DO NOTHING;
                                        """,
                                        (
                                            mapping["id"],
                                            country_code,
                                            obs["as_of_date"],
                                            obs["value"],
                                            obs.get("source_vintage", "DEFAULT"),
                                            # The source's own flag, TIGHTENED by the
                                            # calendar. Sources that publish only
                                            # measured data (World Bank, WGI) omit this
                                            # and get 0; Oxford and FRED set it per
                                            # point. None of them is trusted to call a
                                            # period that has not ENDED a measurement -
                                            # Oxford's per-country history boundary said
                                            # 2026 was historical on 2026-09-10, which
                                            # put 21 projections on screen as current
                                            # sovereign ratings.
                                            int(bool(obs.get("is_forecast", 0))
                                                or is_future_period(obs["as_of_date"])),
                                            run_id,
                                            # As published, where the source's unit or
                                            # period varies by country; None otherwise.
                                            obs.get("unit"),
                                            obs.get("frequency"),
                                        )
                                    )
                            conn.commit()
                            total_inserted += len(observations)
                        unreachable = 0
                    except Exception as e:
                        failures += 1
                        unreachable = unreachable + 1 if not_answering(e) else 0
                        raw_responses.append(f"Mapping: {mapping['indicator_code']}, Country: {country_code}\nERROR {e}")
                        print(f"Error fetching data for {country_code} ({mapping['indicator_code']}): {e}")
                        traceback.print_exc()

            # Compile raw payload reference log
            full_raw_log = "\n\n=== NEXT PAYLOAD ===\n\n".join(raw_responses) if raw_responses else "No responses retrieved."
            # Never SUCCESS by default: a run that wrote nothing, or whose
            # every fetch raised, is recorded FAILED with the reason first.
            status, reason = observation_run_status(attempts, failures, total_inserted)
            if reason:
                full_raw_log = reason + "\n\n" + full_raw_log
                print(reason)
            self.update_run(conn, run_id, status, full_raw_log)
            print(f"Synchronized ingestion run {run_id} ({status}). Inserted {total_inserted} observations.")

        except Exception as e:
            print(f"Fatal error running sync for source {self.source_code}: {e}")
            traceback.print_exc()
            self.update_run(conn, run_id, "FAILED", f"Traceback:\n{traceback.format_exc()}")
        finally:
            conn.close()

    @abstractmethod
    def fetch_and_parse(self, country_code: str, mapping: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
        """
        Abstract method to fetch and parse external indicators.
        Must return (List of observations (dict: as_of_date, value, source_vintage), Raw String payload).
        """
        pass


def observation_run_status(attempts: int, failures: int, inserted: int):
    """(status, reason) for a run that writes quantitative_observations.

    [2026-12-12: TradingEconomics rebuilt its site; every fetch raised, 0 rows
    were written, and BaseIngestor recorded SUCCESS anyway, because it wrote
    SUCCESS whatever its fetches did.]

    The same reasoning as ratings_run_status below. Every insert is keyed by
    its run id, so a working run always writes rows: a run that wrote none
    read nothing, whatever the HTTP status codes said. Some markets failing is
    news about those markets - the run stays green and the count is recorded.
    """
    if attempts <= 0:
        return "FAILED", "nothing was attempted"
    if failures >= attempts:
        return "FAILED", (
            f"every fetch failed ({failures} of {attempts}). The source has most "
            f"likely changed or is down. Nothing was written; the previous "
            f"observations stand.")
    if inserted <= 0:
        return "FAILED", (
            f"0 observations were written from {attempts} fetches ({failures} "
            f"raised). A source that answers but yields nothing has most likely "
            f"changed shape. The previous observations stand.")
    if failures:
        return "SUCCESS", f"{failures} of {attempts} fetches failed; see the log."
    return "SUCCESS", ""


def ratings_run_status(attempted: int, parsed: int, failures: int):
    """(status, reason) for a scraped RATINGS run.

    [user, 2026-09-29: "is the scraping code ... dynamic and automated, meaning
    that if certain values change in the future the data is extracted
    correctly?"]

    The scrapers locate their table by its HEADERS rather than its position, so
    a column moving or a value changing is handled. What they could not handle
    was the page changing shape entirely: every market would return "no ratings
    table", which is a REAL state for an unrated sovereign, so the run counted
    no failures, inserted nothing, and was recorded SUCCESS. The register would
    then quietly stop learning about ratings, and the only visible symptom would
    be scores ageing out months later.

    So: a run in which NOT ONE market yielded a table has not succeeded. Fifty
    sovereigns do not become unrated between two runs; a source that publishes
    nothing at all has changed, and the run must say so while the previous
    observations still stand.
    """
    if attempted <= 0:
        return "FAILED", "no market was attempted"
    if failures >= attempted:
        return "FAILED", f"every market failed ({failures} of {attempted})"
    if parsed <= 0:
        return "FAILED", (
            f"no ratings table was found for ANY of the {attempted} markets "
            f"attempted. A sovereign with no table is a real state, but not all "
            f"of them at once - the page layout or its headers have most likely "
            f"changed. Nothing was written; the previous observations stand."
        )
    return "SUCCESS", ""
