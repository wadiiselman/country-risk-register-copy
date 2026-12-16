"""Every source the register refreshes, in the order they run. ONE list.

The audit page, the background refresh (backend/refresh.py) and run_setup.py
each need it. There used to be two copies, and a source added to one would have
been refreshed from one place and quietly skipped from the other.

Modules are named, not imported: each ingestor brings its own third-party
packages, and a missing one must fail that source alone, not the dashboard.

How OFTEN each is refreshed is seed data (data_sources.refresh_every_days).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Source:
    code: str
    label: str
    module: str
    cls: str
    # "ratings" writes sovereign_rating_observations, "observations" writes
    # quantitative_observations - counting the wrong one would report 0 new
    # rows on a run that worked.
    writes: str
    # Shown on the audit page (markdown: a literal dollar sign is escaped).
    blurb: str
    # The .env variable it cannot run without. Never its value.
    key: Optional[str] = None

    @property
    def has_key(self) -> bool:
        return not self.key or bool(os.environ.get(self.key))


SOURCES = (
    Source('WORLD_BANK', 'World Bank',
           'backend.ingestion.world_bank', 'WorldBankIngestor',
           'observations',
           'GDP growth and inflation, annual, for context; and the WDI months of '
           'import cover, one of the fallbacks for reserve cover.'),
    Source('WORLD_BANK_WGI', 'World Bank WGI',
           'backend.ingestion.wgi', 'WGIIngestor',
           'observations',
           'Governance scores, annual. Political stability feeds the sovereign '
           'dimension; regulatory quality and rule of law, the regulatory dimension.'),
    Source('OXFORD_ECONOMICS', 'Oxford Economics',
           'backend.ingestion.oxford_economics', 'OxfordEconomicsIngestor',
           'observations',
           'FX reserves in months of import cover - the primary reserves source. Also '
           "the reserve stock and Oxford's own risk ratings, shown for context. Needs "
           'OE_API_KEY in .env.',
           key='OE_API_KEY'),
    Source('TRADING_ECONOMICS', 'TradingEconomics',
           'backend.ingestion.trading_economics', 'TradingEconomicsRatingsIngestor',
           'ratings',
           "Sovereign ratings, S&P. No Fitch, and Moody's no longer appears on its "
           'pages.'),
    Source('WIKIPEDIA', 'Wikipedia ratings',
           'backend.ingestion.wikipedia_ratings', 'WikipediaRatingsIngestor',
           'ratings',
           "S&P, Moody's and Fitch from Wikipedia's dated, cited list - the feed of "
           "Fitch and Moody's. Undated or off-scale ratings are refused; a jump of "
           'more than the seeded notches is held for review.'),
    Source('IMF_IL', 'IMF',
           'backend.ingestion.imf_il', 'ImfInternationalLiquidityIngestor',
           'observations',
           'FX reserves in US\\$, monthly. Free, no key. Cross-checks Oxford. Coverage '
           'is counted live in the column to the right.'),
    Source('IMF_ER', 'IMF FX',
           'backend.ingestion.imf_er', 'ImfExchangeRateIngestor',
           'observations',
           'Official exchange rates, monthly. The fallback and cross-check for the '
           'depreciation and volatility measures.'),
    Source('FRANKFURTER', 'Frankfurter',
           'backend.ingestion.frankfurter', 'FrankfurterIngestor',
           'observations',
           'Exchange rates, DAILY, 86 central banks. PRIMARY FX source: the two scored'
           ' depreciations and the volatility are both measured on it.'),
    Source('FRED', 'FRED',
           'backend.ingestion.fred', 'FredIngestor',
           'observations',
           'Ready-made months of cover (IMF AFRREO, goods AND services), plus reserves'
           ' and imports. Per-country series ids. Needs FRED_API_KEY in .env.',
           key='FRED_API_KEY'),
    Source('TRADING_ECONOMICS_MACRO', 'TradingEconomics macro',
           'backend.ingestion.trading_economics_macro', 'TradingEconomicsMacroIngestor',
           'observations',
           "Reserves and imports of goods, stored as published in each market's own "
           'currency. Display only. Scraped.'),
    Source('IMF_DATAMAPPER', 'IMF DataMapper',
           'backend.ingestion.imf_datamapper', 'ImfDataMapperIngestor',
           'observations',
           "The IMF's own Reserve/(Import/12) ratio, annual. Additional information "
           'only. Free, no key.'),
)

BY_CODE = {s.code: s for s in SOURCES}
