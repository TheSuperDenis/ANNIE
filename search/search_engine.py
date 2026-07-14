# search_engine.py
"""A dedicated, self‑contained module that handles *all* outbound web search and summarisation logic for Annie.

Key design goals
-----------------
1. **Recency first** – prefer sources published in the last `recent_days` (default 30) but gracefully fall back when nothing fresh exists.
2. **Provider‑agnostic** – currently supports Google CSE and DuckDuckGo; extra providers/APIs can be plugged in without touching the UI.
3. **Non‑blocking** – heavy network work is off‑thread (via `concurrent.futures.ThreadPoolExecutor`) so Annie’s UI remains responsive.
4. **LLM‑assisted query refinement & summarisation** – optional call‑backs (`refine_fn`, `summarise_fn`) keep the module framework‑agnostic.
5. **Simple contract** – call `engine.search(user_query)` and receive a list of `{url, title, snippet, summary}` dicts.
"""

from __future__ import annotations
from __future__ import annotations      
print("[SearchEngine] loading …")
import concurrent.futures as _fut
import datetime as _dt
import os
import re
import typing as _t
from dataclasses import dataclass, asdict
from dotenv import load_dotenv, find_dotenv
search_dir = os.path.dirname(os.path.abspath(__file__))
# Always load .env from root first, then from local search folder, with override
load_dotenv(find_dotenv(), override=True)  # root-level .env
load_dotenv(os.path.join(search_dir, ".env"), override=True)  # search/ local .env
import requests
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS
from fuzzywuzzy import fuzz 
try:
    from googleapiclient.discovery import build as _build_cse
except ImportError:  # Google API optional
    _build_cse = None  # type: ignore

# ---------------------------------------------------------------------------
# Public data structures
# ---------------------------------------------------------------------------

@dataclass
class SearchResult:
    url: str
    title: str
    snippet: str  # raw snippet from provider (may be empty)
    summary: str  # short LLM‑generated summary after scraping (may be empty)

    def as_dict(self):
        return asdict(self)


# ---------------------------------------------------------------------------
# Core search engine
# ---------------------------------------------------------------------------

class SearchEngine:
    """Centralised search interface used by the UI layer (Annie)."""

    def __init__(
        self,
        *,
        google_api_key: str | None = None,
        google_cse_id: str | None = None,
        recent_days: int = 30,
        refine_fn: _t.Callable[[str], str] | None = None,
        summarise_fn: _t.Callable[[str], str] | None = None,
        max_workers: int = 8,
    ) -> None:
        self.google_api_key = google_api_key or os.getenv("GOOGLE_API_KEY")
        self.google_cse_id = google_cse_id or os.getenv("GOOGLE_CSE_ID")
        self.recent_days = recent_days
        self.refine_fn = refine_fn  # optional LLM function to tighten a raw query
        self.summarise_fn = summarise_fn  # optional LLM summariser for scraped pages
        self._pool = _fut.ThreadPoolExecutor(max_workers=max_workers)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(self, raw_query: str, *, max_results: int = 60) -> list[SearchResult]:
        query = self._refine_query(raw_query)
        print("[SearchEngine] Final search query:", query)

        links = self._google_search(query, max_results)
        print("[SearchEngine] Google returned links:", links)

        if not links:
            links = self._ddg_search(query, max_results)
            print("[SearchEngine] DuckDuckGo fallback returned:", links)

        tasks = [self._pool.submit(self._scrape_and_summarise, url) for url in links]
        raw_results = [t.result() for t in tasks if t.result()]

        # --- relevance scoring ----------------------------------------------------
        scored: list[tuple[int, SearchResult]] = []
        needle = query.lower()

        for res in raw_results:
            haystack = f"{res.title} {(res.summary or res.snippet)}".lower()
            score = fuzz.token_set_ratio(needle, haystack)
            scored.append((score, res))

        # drop obviously irrelevant hits (<35) and sort the rest
        filtered = [r for s, r in scored if s >= 45]   # tighter gate → only clearly relevant pages
        filtered.sort(
            key=lambda r: fuzz.token_set_ratio(needle, f"{r.title} {(r.summary or r.snippet)}".lower()),
            reverse=True,
        )

        # fall back gracefully if everything was filtered out
        return filtered or [r for _, r in scored][:max_results]

    # ------------------------------------------------------------------
    # Provider helpers
    # ------------------------------------------------------------------

    def _google_search(self, query: str, max_results: int) -> list[str]:
        """Try google-api-python-client first; fall back to raw HTTP if the
        client lib isn’t installed or raises."""
        
        if not (self.google_api_key and self.google_cse_id):
            print("[SearchEngine] → Google keys missing – skipping CSE")   # DEBUG
            return []
            
        # 1️⃣  Preferred: google-api-python-client
        if _build_cse:
            try:
                service = _build_cse("customsearch", "v1",
                                    developerKey=self.google_api_key)
                res = (service.cse()
                            .list(q=query,
                                    cx=self.google_cse_id,
                                    num=min(max_results, 10),
                                    dateRestrict=f"d{self.recent_days}")
                            .execute())
                return [item["link"] for item in res.get("items", [])]
            except Exception:
                print("[SearchEngine] ○ google-api-python-client failed, falling back") # DEBUG

        # 2️⃣  Fallback: direct REST call
        try:
            params = {"key": self.google_api_key,
                    "cx": self.google_cse_id,
                    "q": query,
                    "num": min(max_results, 10),
                    "dateRestrict": f"d{self.recent_days}"}
            res = requests.get("https://www.googleapis.com/customsearch/v1",
                            params=params, timeout=8).json()
            return [item["link"] for item in res.get("items", [])]
        except Exception:
            print("[SearchEngine] × DuckDuckGo query failed")      # DEBUG
            return []

    def _ddg_search(self, query: str, max_results: int) -> list[str]:
        try:
            with DDGS() as ddgs:
                return [r["href"] for r in ddgs.text(query, max_results=max_results)]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Refinement / summarisation helpers
    # ------------------------------------------------------------------

    def _refine_query(self, raw: str) -> str:
        if self.refine_fn:
            try:
                return self.refine_fn(raw)
            except Exception:
                pass  # fall back gracefully
        # naive fallback: strip polite filler words & collapse spaces
        cleaned = re.sub(r"\b(please|could you|can you|would you)\b", "", raw, flags=re.I)
        return " ".join(cleaned.split())

    def _scrape_and_summarise(self, url: str) -> SearchResult | None:
        headers = {"User-Agent": "Mozilla/5.0"}
        try:
            resp = requests.get(url, timeout=8, headers=headers)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            title   = (soup.title.string.strip() if soup.title else url)[:120]
            body    = " ".join(t for t in soup.stripped_strings)[:6000]
            snippet = body[:300] + ("…" if len(body) > 300 else "")
            summary = ""
            if self.summarise_fn:
                summary = self.summarise_fn(body[:3000])
            return SearchResult(url, title, snippet, summary)
        except Exception:
            # could not fetch → return bare link so UI still has something
            return SearchResult(url, title=url, snippet="", summary="")
            
        # after obtaining `body = …`
        price_match = re.search(r"\$?\d{1,4}(?:\.\d{1,2})?\s?(?:USD|US\$)?", body)
        if price_match and "stock price" in body.lower():
            snippet = f"Current price ≈ {price_match.group(0)}"

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def shutdown(self):
        """Call from the UI on app exit to free thread‑pool resources."""
        self._pool.shutdown(wait=False)
        
    
    
    def summarise_results(self, raw_query: str, *, max_results: int = 5) -> str:
        """Return a markdown-ready block summarising the top search hits.
        Keeps all search + summarisation logic inside the engine."""
        results = self.search(raw_query, max_results=max_results)
        if not results:
            return ""
        return "\n\n".join(
            f"🔗 {r.url}\n{r.summary or r.snippet}" for r in results
        )
