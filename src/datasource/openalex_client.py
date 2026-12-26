"""Centralized OpenAlex REST API client with auth, cursor paging, retries, caching, and credit tracking."""

from __future__ import annotations

import time
from typing import Any, Optional

import requests

from src.config.settings import AppSettings
from src.database.cache import SQLiteCache
from src.datasource.base import (
    BaseDataSource,
    FetchResult,
    ProgressCallback,
    RateLimitInfo,
    SearchQuery,
)
from src.datasource.exceptions import (
    OpenAlexAPIError,
    OpenAlexAuthError,
    OpenAlexNetworkError,
    OpenAlexRateLimitError,
)

OPENALEX_BASE_URL = "https://api.openalex.org"


def _parse_int_header(headers: dict[str, Any], name: str) -> Optional[int]:
    val = headers.get(name)
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _extract_rate_limit_headers(headers: dict[str, Any]) -> RateLimitInfo:
    return RateLimitInfo(
        credits_limit=_parse_int_header(headers, "X-RateLimit-Limit"),
        credits_remaining=_parse_int_header(headers, "X-RateLimit-Remaining"),
        last_request_credits=_parse_int_header(headers, "X-RateLimit-Credits-Used"),
        resets_in_seconds=_parse_int_header(headers, "X-RateLimit-Reset"),
    )


def _normalize_openalex_id(raw_id: str, prefix: str) -> str:
    val = raw_id.strip()
    if not val:
        return ""
    if val.startswith("https://openalex.org/"):
        return val
    if val.upper().startswith(prefix.upper()):
        return f"https://openalex.org/{val.upper()}"
    return val


class OpenAlexClient(BaseDataSource):
    """OpenAlex REST API client supporting API key auth, cursor pagination, retries, and SQLite caching."""

    source_name = "openalex"

    def __init__(
        self,
        settings: AppSettings,
        cache: Optional[SQLiteCache] = None,
        timeout: int = 30,
        max_retries: int = 3,
        session: Optional[requests.Session] = None,
    ):
        self.settings = settings
        self.cache = cache
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.last_rate_limit: Optional[RateLimitInfo] = None

    def _build_headers(self) -> dict[str, str]:
        ua = "ResearchIntelligencePlatform/1.0"
        if self.settings.openalex_mailto.strip():
            ua = f"{ua} (mailto:{self.settings.openalex_mailto.strip()})"
        headers = {
            "Accept": "application/json",
            "User-Agent": ua,
        }
        if self.settings.has_api_key:
            headers["Authorization"] = f"Bearer {self.settings.openalex_api_key.strip()}"
        return headers

    def _request_json(
        self,
        endpoint: str,
        params: Optional[dict[str, Any]] = None,
        use_cache: bool = True,
    ) -> tuple[dict[str, Any], int, bool, RateLimitInfo]:
        """Perform GET request with cache lookup, retry/backoff, and typed exceptions."""
        req_params = dict(params or {})
        if self.settings.openalex_mailto.strip():
            req_params.setdefault("mailto", self.settings.openalex_mailto.strip())

        if use_cache and self.cache is not None:
            cached = self.cache.get(endpoint, req_params)
            if cached is not None:
                return cached, 200, True, RateLimitInfo()

        url = f"{OPENALEX_BASE_URL}/{endpoint.lstrip('/')}"
        headers = self._build_headers()

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                resp = self.session.get(
                    url,
                    params=req_params,
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    time.sleep(1.5 * (2**attempt))
                    continue
                raise OpenAlexNetworkError(
                    f"Network error contacting OpenAlex API: {exc}"
                ) from exc

            rate_info = _extract_rate_limit_headers(dict(resp.headers))
            if (
                rate_info.credits_limit is not None
                or rate_info.credits_remaining is not None
            ):
                self.last_rate_limit = rate_info

            if resp.status_code == 200:
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise OpenAlexAPIError(
                        "OpenAlex API returned invalid JSON.", http_status=200
                    ) from exc
                if use_cache and self.cache is not None:
                    self.cache.set(endpoint, req_params, data, http_status=200)
                return data, 200, False, rate_info

            if resp.status_code in (401, 403):
                detail = resp.text[:300]
                raise OpenAlexAuthError(
                    "OpenAlex API authentication failed (HTTP 401/403). "
                    "Please verify your API key in API Settings. "
                    f"Details: {detail}",
                    http_status=resp.status_code,
                )

            if resp.status_code == 429:
                if attempt < self.max_retries - 1:
                    time.sleep(2.0 * (2**attempt))
                    continue
                raise OpenAlexRateLimitError(
                    "OpenAlex API rate limit or daily credit budget exceeded (HTTP 429). "
                    "Wait before retrying or check remaining daily credits in API Settings.",
                    http_status=429,
                    reset_seconds=rate_info.resets_in_seconds,
                )

            if resp.status_code >= 500:
                if attempt < self.max_retries - 1:
                    time.sleep(1.5 * (2**attempt))
                    continue
                raise OpenAlexAPIError(
                    f"OpenAlex server error (HTTP {resp.status_code}): {resp.text[:300]}",
                    http_status=resp.status_code,
                )

            raise OpenAlexAPIError(
                f"OpenAlex API request failed (HTTP {resp.status_code}): {resp.text[:300]}",
                http_status=resp.status_code,
            )

        raise OpenAlexNetworkError(f"Failed after retries: {last_exc}")

    def get_rate_limit_status(self) -> Optional[RateLimitInfo]:
        """Query OpenAlex `/rate-limit` endpoint (requires API key)."""
        if not self.settings.has_api_key:
            return None
        data, _, _, _ = self._request_json("rate-limit", params={}, use_cache=False)
        rl = data.get("rate_limit") or {}
        info = RateLimitInfo(
            credits_limit=rl.get("credits_limit"),
            credits_used=rl.get("credits_used"),
            credits_remaining=rl.get("credits_remaining"),
            resets_in_seconds=rl.get("resets_in_seconds"),
            resets_at=rl.get("resets_at"),
        )
        self.last_rate_limit = info
        return info

    def test_connection(self) -> dict[str, Any]:
        """Test live OpenAlex API connectivity and return rate-limit/credit details if available."""
        try:
            data, status, _, rate_info = self._request_json(
                "works",
                params={"per-page": 1},
                use_cache=False,
            )
            meta_count = (data.get("meta") or {}).get("count", 0)
            rl_detail = None
            if self.settings.has_api_key:
                try:
                    rl_detail = self.get_rate_limit_status()
                except Exception:
                    rl_detail = rate_info
            else:
                rl_detail = rate_info

            return {
                "ok": True,
                "http_status": status,
                "total_openalex_works": meta_count,
                "has_api_key": self.settings.has_api_key,
                "rate_limit": rl_detail,
                "error": None,
            }
        except Exception as exc:
            return {
                "ok": False,
                "http_status": getattr(exc, "http_status", None),
                "total_openalex_works": None,
                "has_api_key": self.settings.has_api_key,
                "rate_limit": self.last_rate_limit,
                "error": str(exc),
            }

    @staticmethod
    def build_filter_string(query: SearchQuery) -> str:
        """Convert unified SearchQuery into an OpenAlex `filter` parameter string."""
        filters: list[str] = []

        if query.year_start is not None and query.year_end is not None:
            if query.year_start == query.year_end:
                filters.append(f"publication_year:{query.year_start}")
            else:
                filters.append(f"publication_year:{query.year_start}-{query.year_end}")
        elif query.year_start is not None:
            filters.append(f"from_publication_date:{query.year_start}-01-01")
        elif query.year_end is not None:
            filters.append(f"to_publication_date:{query.year_end}-12-31")

        if query.author_id.strip():
            filters.append(
                f"authorships.author.id:{_normalize_openalex_id(query.author_id, 'A')}"
            )
        if query.institution_id.strip():
            filters.append(
                f"authorships.institutions.id:{_normalize_openalex_id(query.institution_id, 'I')}"
            )
        if query.country_code.strip():
            filters.append(f"authorships.countries:{query.country_code.strip().upper()}")
        if query.source_id.strip():
            filters.append(
                f"primary_location.source.id:{_normalize_openalex_id(query.source_id, 'S')}"
            )
        if query.issn.strip():
            filters.append(f"primary_location.source.issn:{query.issn.strip()}")
        if query.topic_id.strip():
            filters.append(
                f"primary_topic.id:{_normalize_openalex_id(query.topic_id, 'T')}"
            )
        if query.work_type.strip():
            filters.append(f"type:{query.work_type.strip()}")
        elif query.exclude_preprints:
            filters.append("type:!preprint")
        if query.is_oa is True:
            filters.append("open_access.is_oa:true")
        elif query.is_oa is False:
            filters.append("open_access.is_oa:false")
        if query.min_citations is not None and query.min_citations > 0:
            filters.append(f"cited_by_count:>{query.min_citations - 1}")

        return ",".join(filters)

    def search_works(
        self,
        query: SearchQuery,
        use_cache: bool = True,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> FetchResult:
        """Fetch works from OpenAlex with cursor pagination and clear empty vs. error handling."""
        base_params: dict[str, Any] = {
            "per-page": min(200, max(1, min(query.per_page, query.max_records))),
        }
        if query.keyword.strip():
            base_params["search"] = query.keyword.strip()
        filter_str = self.build_filter_string(query)
        if filter_str:
            base_params["filter"] = filter_str
        if query.sort.strip():
            base_params["sort"] = query.sort.strip()

        collected: list[dict[str, Any]] = []
        total_hits = 0
        total_credits = 0
        all_cached = True
        latest_rate: Optional[RateLimitInfo] = None

        # Use cursor paging when API key is configured or >1 page is requested.
        # Without API key, single-page retrieval avoids HTTP 401 on cursor paging.
        use_cursor = self.settings.has_api_key or query.max_records > base_params["per-page"]
        cursor: Optional[str] = "*" if use_cursor else None
        page_num = 0

        try:
            while len(collected) < query.max_records:
                page_num += 1
                params = dict(base_params)
                remaining = query.max_records - len(collected)
                params["per-page"] = min(base_params["per-page"], remaining)
                if cursor is not None:
                    params["cursor"] = cursor

                data, http_status, from_cache, rate_info = self._request_json(
                    "works", params=params, use_cache=use_cache
                )
                if not from_cache:
                    all_cached = False
                if rate_info.last_request_credits:
                    total_credits += rate_info.last_request_credits
                if (
                    rate_info.credits_remaining is not None
                    or rate_info.credits_limit is not None
                ):
                    latest_rate = rate_info

                meta = data.get("meta") or {}
                total_hits = int(meta.get("count") or 0)
                results = data.get("results") or []

                if page_num == 1 and total_hits == 0:
                    return FetchResult(
                        status="empty",
                        data_source=self.source_name,
                        total_hits=0,
                        fetched_count=0,
                        works=[],
                        from_cache=all_cached,
                        http_status=http_status,
                        credits_used=total_credits,
                        rate_limit=latest_rate,
                    )

                if not results:
                    break

                collected.extend(results)
                if progress_callback:
                    target = min(total_hits, query.max_records) if total_hits else query.max_records
                    progress_callback(len(collected), target, page_num)

                if not use_cursor:
                    break

                next_cursor = meta.get("next_cursor")
                if not next_cursor:
                    break
                cursor = next_cursor

            return FetchResult(
                status="success" if collected else "empty",
                data_source=self.source_name,
                total_hits=total_hits,
                fetched_count=len(collected),
                works=collected[: query.max_records],
                from_cache=all_cached,
                http_status=200,
                credits_used=total_credits,
                rate_limit=latest_rate,
            )
        except Exception as exc:
            return FetchResult(
                status="error",
                data_source=self.source_name,
                total_hits=total_hits,
                fetched_count=len(collected),
                works=[],  # Do not return partial corrupt state on error
                from_cache=False,
                http_status=getattr(exc, "http_status", None),
                credits_used=total_credits,
                rate_limit=latest_rate or self.last_rate_limit,
                error_message=str(exc),
            )

    def lookup_sources(
        self, query_text: str, per_page: int = 10, use_cache: bool = True
    ) -> list[dict[str, Any]]:
        """Search OpenAlex Sources (journals) by name or ISSN."""
        params: dict[str, Any] = {"per-page": min(25, per_page)}
        text = query_text.strip()
        if not text:
            return []
        if "-" in text and len(text) == 9 and text.replace("-", "").isalnum():
            params["filter"] = f"issn:{text}"
        else:
            params["search"] = text
        data, _, _, _ = self._request_json("sources", params=params, use_cache=use_cache)
        return data.get("results") or []

    def lookup_authors(
        self, query_text: str, per_page: int = 10, use_cache: bool = True
    ) -> list[dict[str, Any]]:
        """Search OpenAlex Authors by name or ORCID."""
        text = query_text.strip()
        if not text:
            return []
        params: dict[str, Any] = {"per-page": min(25, per_page), "search": text}
        data, _, _, _ = self._request_json("authors", params=params, use_cache=use_cache)
        return data.get("results") or []

    def fetch_journal_citation_profile(
        self,
        work_ids: list[str],
        target_source_id: str,
        top_n: int = 10,
        exclude_self: bool = False,
        batch_size: int = 50,
        use_cache: bool = True,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> dict[str, Any]:
        """
        WoS-style journal citation profile via OpenAlex `group_by=primary_location.source.id`:
        - outgoing_cited: Journals that the target journal's works cite (`filter=cited_by:...`)
        - incoming_citing: Journals whose works cite the target journal (`filter=cites:...`)
        """
        from collections import defaultdict

        short_ids = [w.split("/")[-1] for w in work_ids if w]
        if not short_ids:
            return {"outgoing": [], "incoming": [], "analyzed_works": 0, "error": None}

        batches = [
            short_ids[i : i + batch_size]
            for i in range(0, len(short_ids), batch_size)
        ]
        out_counts: dict[str, int] = defaultdict(int)
        in_counts: dict[str, int] = defaultdict(int)
        names: dict[str, str] = {}

        total_steps = len(batches) * 2
        step = 0
        try:
            for batch in batches:
                joined = "|".join(batch)
                # 1. Outgoing: works referenced/cited BY these papers
                d_out, _, _, _ = self._request_json(
                    "works",
                    params={
                        "filter": f"cited_by:{joined}",
                        "group_by": "primary_location.source.id",
                        "per-page": 50,
                    },
                    use_cache=use_cache,
                )
                for bucket in d_out.get("group_by") or []:
                    key = bucket.get("key")
                    name = bucket.get("key_display_name")
                    cnt = int(bucket.get("count") or 0)
                    if not key or key.endswith("/null") or not name:
                        continue
                    out_counts[key] += cnt
                    names[key] = name
                step += 1
                if progress_callback:
                    progress_callback(step, total_steps, step)

                # 2. Incoming: works that CITE these papers
                d_in, _, _, _ = self._request_json(
                    "works",
                    params={
                        "filter": f"cites:{joined}",
                        "group_by": "primary_location.source.id",
                        "per-page": 50,
                    },
                    use_cache=use_cache,
                )
                for bucket in d_in.get("group_by") or []:
                    key = bucket.get("key")
                    name = bucket.get("key_display_name")
                    cnt = int(bucket.get("count") or 0)
                    if not key or key.endswith("/null") or not name:
                        continue
                    in_counts[key] += cnt
                    names[key] = name
                step += 1
                if progress_callback:
                    progress_callback(step, total_steps, step)

            def _to_ranked(counter: dict[str, int]) -> list[dict[str, Any]]:
                items = [
                    {
                        "journal_name": names[k],
                        "source_id": k,
                        "citations": v,
                        "is_self_citation": (k == target_source_id),
                    }
                    for k, v in counter.items()
                    if not (exclude_self and k == target_source_id)
                ]
                items.sort(key=lambda x: x["citations"], reverse=True)
                return items[:top_n]

            return {
                "outgoing": _to_ranked(out_counts),
                "incoming": _to_ranked(in_counts),
                "analyzed_works": len(short_ids),
                "error": None,
            }
        except Exception as exc:
            return {
                "outgoing": [],
                "incoming": [],
                "analyzed_works": len(short_ids),
                "error": str(exc),
            }
