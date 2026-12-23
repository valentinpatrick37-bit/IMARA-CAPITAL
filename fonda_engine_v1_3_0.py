#!/usr/bin/env python3
"""FONDA IMARA v1 — local macro-data diagnostics and optional IMARA bridge producer.

Default mode is diagnostic-only. Use --send to post one validated report to the
local IMARA bridge, and --watch --send to repeat at a configured interval.
No trading orders are sent by this program.
"""
from __future__ import annotations

import argparse
import csv
import difflib
import email.utils
import io
import json
import math
import os
import re
import ssl
import certifi
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date, datetime, time as dt_time, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

VERSION = "FONDA-IMARA-1.3.1"
ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "fonda-engine-config.json"
HOST_CONFIG_PATH = ROOT / "fonda-host.json"
TREASURY_XML = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
FRED_OBS_URL = "https://api.stlouisfed.org/fred/series/observations"
BLS_ICS_URL = "https://www.bls.gov/schedule/news_release/bls.ics"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
BEA_URL = "https://www.bea.gov/news/schedule/"
NEWS_FEEDS = [
    ("BLS · Emploi", "https://www.bls.gov/feed/empsit.rss"),
    ("BLS · Inflation CPI", "https://www.bls.gov/feed/cpi.rss"),
    ("BLS · Inflation PPI", "https://www.bls.gov/feed/ppi.rss"),
    ("BLS · JOLTS", "https://www.bls.gov/feed/jolts.rss"),
    ("Federal Reserve · Politique monétaire", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("Federal Reserve · Communiqués", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Federal Reserve · Discours", "https://www.federalreserve.gov/feeds/speeches.xml"),
]
USER_AGENT = "FONDA-IMARA/1.3.1 (personal macro analytics; contact configured locally)"
TIMEOUT_SECONDS = 25
_LAST_SRC: dict[str, Any] = {}  # v1.3 : dernières sources collectées par compute_report

DEFAULT_CONFIG = {
    "fred_api_key": "",
    "fred_dollar_series": "DTWEXBGS",
    "poll_seconds": 900,
    "rate_max_age_calendar_days": 5,
    "dollar_max_age_calendar_days": 14,
    "send_degraded_reports": False,
    "display_timezone": "Europe/Lisbon",
    "scheduled_report_times": ["07:45", "14:00", "20:00"],
    "market_data_provider": "BiQuote public REST API",
    "market_quote_max_age_hours": 72,
    "calendar_provider": "BiQuote public economic calendar",
    "market_news_provider": "BiQuote aggregated market news",
    "gb_calendar_countries": "GB",
    "jp_calendar_countries": "JP",
    "xauusd_symbols": ["XAUUSD"],
    "gbpusd_symbols": ["GBPUSD"],
    "usdjpy_symbols": ["USDJPY"],
    "eurjpy_symbols": ["EURJPY"],
}

class SourceError(RuntimeError):
    pass


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceError(f"Impossible de lire {path.name}: {exc}") from exc


def save_default_config() -> None:
    if CONFIG_PATH.exists():
        return
    CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def http_get(url: str, accept: str = "*/*") -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": accept},
    )
    try:
        # Use certifi's maintained CA bundle while keeping TLS verification enabled.
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(
            req,
            timeout=TIMEOUT_SECONDS,
            context=ssl_context,
        ) as response:
            body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise SourceError("Réponse trop volumineuse (limite 2 Mo)")
            if response.status < 200 or response.status >= 300:
                raise SourceError(f"HTTP {response.status}")
            return body
    except SourceError:
        raise
    except Exception as exc:
        raise SourceError(
            f"Source inaccessible: {exc.__class__.__name__}: {exc}"
        ) from exc


def parse_float(v: Any) -> float | None:
    if v is None:
        return None
    text = str(v).strip()
    if not text or text.lower() in {"na", "n/a", "null", "none", ".", "nan"}:
        return None
    text = re.sub(r"[dDfFmM]$", "", text)
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_date(value: Any) -> date | None:
    text = str(value or "").strip()
    text = re.sub(r"^datetime'|'$", "", text, flags=re.I)
    text = text.replace("Z", "+00:00")
    for candidate in (text[:10], text):
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


_TREASURY_MEMORY_CACHE: dict[tuple[str, int], tuple[float, list[dict[str, Any]]]] = {}


def treasury_rows(dataset: str, year: int) -> list[dict[str, Any]]:
    cache_key = (dataset, year)
    cached = _TREASURY_MEMORY_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < 30:
        return cached[1]
    query = urllib.parse.urlencode({"data": dataset, "field_tdr_date_value": str(year)})
    url = TREASURY_XML + "?" + query
    raw = http_get(url, "application/atom+xml, application/xml, text/xml, */*")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SourceError(f"XML Trésor invalide pour {dataset}: {exc}") from exc
    results: list[dict[str, Any]] = []
    for entry in root.iter():
        if entry.tag.rsplit("}", 1)[-1] != "entry":
            continue
        row: dict[str, Any] = {}
        for node in entry.iter():
            if node is entry or len(node) > 0:
                continue
            key = node.tag.rsplit("}", 1)[-1]
            val = node.text.strip() if node.text else ""
            row[key] = val
        if row:
            results.append(row)
    if not results:
        # Some feed responses omit Atom entry wrapper differences; parse every properties block.
        for props in root.iter():
            if props.tag.rsplit("}", 1)[-1] != "properties":
                continue
            row = {x.tag.rsplit("}", 1)[-1]: (x.text or "").strip() for x in list(props)}
            if row:
                results.append(row)
    _TREASURY_MEMORY_CACHE[cache_key] = (time.monotonic(), results)
    return results


def row_field(row: dict[str, Any], candidates: tuple[str, ...]) -> float | None:
    lowered = {k.lower(): v for k, v in row.items()}
    for candidate in candidates:
        if candidate.lower() in lowered:
            val = parse_float(lowered[candidate.lower()])
            if val is not None:
                return val
    return None


def row_date(row: dict[str, Any]) -> date | None:
    for key, value in row.items():
        if key.lower() in {"new_date", "date", "observation_date", "tdr_date"}:
            parsed = parse_date(value)
            if parsed:
                return parsed
    for value in row.values():
        parsed = parse_date(value)
        if parsed:
            return parsed
    return None


def fetch_treasury(dataset: str, candidates: tuple[str, ...], year: int) -> list[dict[str, Any]]:
    all_rows: list[dict[str, Any]] = []
    for y in (year - 1, year):
        rows = treasury_rows(dataset, y)
        for row in rows:
            d = row_date(row)
            val = row_field(row, candidates)
            if d and val is not None:
                all_rows.append({"date": d.isoformat(), "value": val, "source": "U.S. Treasury", "dataset": dataset})
    dedup = {r["date"]: r for r in all_rows}
    return sorted(dedup.values(), key=lambda r: r["date"])


def fred_observations(api_key: str, series_id: str, start: date) -> list[dict[str, Any]]:
    if not api_key:
        raise SourceError("Clé API FRED absente dans fonda-engine-config.json")
    params = {
        "series_id": series_id,
        "api_key": api_key,
        "file_type": "json",
        "observation_start": start.isoformat(),
        "sort_order": "desc",
        "limit": "30",
    }
    raw = http_get(FRED_OBS_URL + "?" + urllib.parse.urlencode(params), "application/json")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceError("Réponse FRED JSON invalide") from exc
    if data.get("error_code") or not isinstance(data.get("observations"), list):
        message = data.get("error_message") or "structure inattendue"
        raise SourceError("FRED: " + str(message)[:180])
    rows = []
    for item in data["observations"]:
        d = parse_date(item.get("date"))
        value = parse_float(item.get("value"))
        if d and value is not None:
            rows.append({"date": d.isoformat(), "value": value, "source": "FRED / Federal Reserve", "series": series_id})
    return sorted(rows, key=lambda r: r["date"])


def change_over_observations(rows: list[dict[str, Any]], periods: int = 5) -> dict[str, Any] | None:
    if len(rows) < periods + 1:
        return None
    latest = rows[-1]
    previous = rows[-1 - periods]
    delta = float(latest["value"]) - float(previous["value"])
    return {
        "latest": float(latest["value"]),
        "latest_date": latest["date"],
        "previous": float(previous["value"]),
        "previous_date": previous["date"],
        "absolute_change": delta,
        "observations_apart": periods,
    }


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def dollar_component(change_pct: float | None) -> int:
    if change_pct is None:
        return 0
    # A rising broad USD index is a headwind for gold; falling USD is supportive.
    if change_pct >= 0.50: return -45
    if change_pct >= 0.30: return -30
    if change_pct >= 0.12: return -15
    if change_pct <= -0.50: return 45
    if change_pct <= -0.30: return 30
    if change_pct <= -0.12: return 15
    return 0


def rate_component(real_change_bps: float | None, nominal_change_bps: float | None) -> int:
    score = 0
    # Rising real yields generally raise the opportunity cost of holding non-yielding gold.
    if real_change_bps is not None:
        if real_change_bps >= 15: score -= 25
        elif real_change_bps >= 8: score -= 18
        elif real_change_bps >= 3: score -= 8
        elif real_change_bps <= -15: score += 25
        elif real_change_bps <= -8: score += 18
        elif real_change_bps <= -3: score += 8
    if nominal_change_bps is not None:
        if nominal_change_bps >= 15: score -= 10
        elif nominal_change_bps >= 7: score -= 5
        elif nominal_change_bps <= -15: score += 10
        elif nominal_change_bps <= -7: score += 5
    return int(clamp(score, -35, 35))


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.rows: list[list[str]] = []
        self.cells: list[str] | None = None
        self.cell_text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.cells = []
        elif tag in {"td", "th"} and self.cells is not None:
            self.cell_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self.cells is not None and self.cell_text is not None:
            self.cells.append(" ".join("".join(self.cell_text).split()))
            self.cell_text = None
        elif tag == "tr" and self.cells is not None:
            if self.cells:
                self.rows.append(self.cells)
            self.cells = None
            self.cell_text = None

    def handle_data(self, data: str) -> None:
        self.parts.append(data)
        if self.cell_text is not None:
            self.cell_text.append(data)


def us_eastern_offset_minutes(local_dt: datetime) -> int:
    """US Eastern DST offset, using the post-2007 second-Sunday/first-Sunday rule."""
    year = local_dt.year
    march1 = date(year, 3, 1)
    first_sun_march = 1 + ((6 - march1.weekday()) % 7)
    second_sun_march = first_sun_march + 7
    nov1 = date(year, 11, 1)
    first_sun_nov = 1 + ((6 - nov1.weekday()) % 7)
    dst_start = datetime(year, 3, second_sun_march, 2, 0)
    dst_end = datetime(year, 11, first_sun_nov, 2, 0)
    return -240 if dst_start <= local_dt < dst_end else -300


def eastern_local_to_utc(value: datetime) -> datetime:
    offset = us_eastern_offset_minutes(value)
    return (value - timedelta(minutes=offset)).replace(tzinfo=timezone.utc)


def parse_ics_datetime(value: str, tzid: str | None) -> datetime | None:
    value = value.strip()
    try:
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if "T" not in value:
            local = datetime.strptime(value, "%Y%m%d")
            local = local.replace(hour=8, minute=30)
        else:
            local = datetime.strptime(value, "%Y%m%dT%H%M%S") if len(value) >= 15 else datetime.strptime(value, "%Y%m%dT%H%M")
        # BLS/calendar producers may use the IANA name or a common US alias.
        # These aliases all mean US Eastern local time, including DST rules.
        zone = (tzid or "").strip().lower().replace("-", "_").replace(" ", "_")
        eastern_aliases = {
            "america/new_york", "us/eastern", "us/east_indiana",
            "est5edt", "eastern", "eastern_time", "eastern_standard_time",
            "eastern_daylight_time", "canada/eastern",
        }
        if zone in eastern_aliases or "new_york" in zone:
            return eastern_local_to_utc(local)
        if tzid and zone not in {"utc", "etc/utc", "gmt", "zulu"}:
            # Unknown timezone: don't guess silently.
            return None
        return local.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def unfold_ics(text: str) -> list[str]:
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def _parse_bls_ics(raw: str, now: datetime) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current: dict[str, str] | None = None
    for line in unfold_ics(raw):
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            current = {}
        elif upper == "END:VEVENT" and current is not None:
            summary_pair = next(((k, v) for k, v in current.items() if k.split(";", 1)[0].upper() == "SUMMARY"), None)
            summary = (summary_pair[1] if summary_pair else "Publication BLS").strip()
            start_pair = next(((k, v) for k, v in current.items() if k.split(";", 1)[0].upper() == "DTSTART"), None)
            if start_pair:
                start_key, raw_start = start_pair
                tzid_match = re.search(r"(?:^|;)TZID=([^;:]+)", start_key, re.I)
                tzid = tzid_match.group(1) if tzid_match else None
                begins = parse_ics_datetime(raw_start, tzid)
                if begins and now - timedelta(days=2) <= begins <= now + timedelta(days=45):
                    impact = any(k in summary.lower() for k in (
                        "employment situation", "consumer price index", "producer price index",
                        "import and export prices", "job openings", "employment cost index",
                        "productivity and costs", "real earnings", "unemployment"
                    ))
                    events.append({"title": summary, "start": begins, "source": "BLS", "high_impact": impact,
                                   "url": "https://www.bls.gov/schedule/news_release/bls.ics"})
            current = None
        elif current is not None and ":" in line:
            key, value = line.split(":", 1)
            current[key] = value
    return events


def _fetch_bls_html_events(now: datetime) -> tuple[list[dict[str, Any]], str | None]:
    """Fallback parser for the official BLS year calendar/list page.

    The BLS page labels its scheduled-release times as Eastern Time. Only rows
    with an explicit release time are used; all-day holidays are not treated as
    economic release events.
    """
    url = f"https://www.bls.gov/schedule/{now.year}/home.htm"
    try:
        html = http_get(url, "text/html, */*").decode("utf-8", errors="replace")
    except SourceError as exc:
        return [], f"Calendrier HTML BLS inaccessible: {exc}"
    parser = TextExtractor()
    parser.feed(html)
    text = " ".join(" ".join(parser.parts).split())
    weekday = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
    month = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    pattern = re.compile(
        rf"\b{weekday},?\s+({month})\s+(\d{{1,2}}),\s*(\d{{4}})\s+"
        r"(\d{1,2}):(\d{2})\s*(AM|PM)\b",
        re.I,
    )
    matches = list(pattern.finditer(text))
    events: list[dict[str, Any]] = []
    month_numbers = month_map()
    for index, match in enumerate(matches):
        mon = month_numbers[match.group(1).lower()]
        day = int(match.group(2))
        year = int(match.group(3))
        hour = int(match.group(4)) % 12
        minute = int(match.group(5))
        if match.group(6).upper() == "PM":
            hour += 12
        try:
            begins = eastern_local_to_utc(datetime(year, mon, day, hour, minute))
        except ValueError:
            continue
        if not (now - timedelta(days=2) <= begins <= now + timedelta(days=45)):
            continue
        title_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        title = text[match.end():title_end].strip()
        # Stop at page-level boilerplate if this is the final listed event.
        title = re.split(r"\b(?:NOTE: All times|Last Modified Date|Get updates to this content)\b", title, maxsplit=1, flags=re.I)[0]
        title = re.sub(r"\s+", " ", title).strip(" |·")
        if not title or title.lower() in {"release", "release calendar"}:
            continue
        impact = any(k in title.lower() for k in (
            "employment situation", "consumer price index", "producer price index",
            "import and export prices", "job openings and labor turnover",
            "employment cost index", "productivity and costs", "real earnings",
            "unemployment"
        ))
        events.append({
            "title": title[:180], "start": begins, "source": "BLS",
            "high_impact": impact, "url": url
        })
    # Deduplicate rows that may be repeated in responsive/hidden page layouts.
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for event in events:
        unique[(event["title"], event["start"].isoformat())] = event
    return sorted(unique.values(), key=lambda e: e["start"]), None


def fetch_bls_events(now: datetime) -> tuple[list[dict[str, Any]], bool, str | None]:
    ics_error = None
    try:
        raw = http_get(BLS_ICS_URL, "text/calendar, text/plain, */*").decode("utf-8-sig", errors="replace")
        events = _parse_bls_ics(raw, now)
        if events:
            return events, True, None
        ics_error = "Calendrier ICS récupéré, mais aucun événement n’a été reconnu dans la fenêtre prévue"
    except SourceError as exc:
        events = []
        ics_error = f"Calendrier ICS inaccessible : {exc}"

    # Fallback to the official BLS annual HTML calendar. This prevents a
    # timezone/property-format change in the ICS feed from disabling FONDA.
    html_events, html_error = _fetch_bls_html_events(now)
    if html_events:
        return html_events, True, None
    details = "; ".join(x for x in (ics_error, html_error) if x)
    return [], False, details or "Aucun événement BLS lisible dans la fenêtre prévue"


def month_map() -> dict[str, int]:
    return {name.lower(): i for i, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}


def fetch_fomc_events(now: datetime) -> tuple[list[dict[str, Any]], bool, str | None]:
    try:
        html = http_get(FOMC_URL, "text/html, */*").decode("utf-8", errors="replace")
    except SourceError as exc:
        return [], False, str(exc)
    parser = TextExtractor()
    parser.feed(html)
    text = " ".join(" ".join(parser.parts).split())
    today_year = now.year
    months = month_map()
    events: list[dict[str, Any]] = []
    # Parse date ranges within each explicit year section to avoid assigning meetings to the wrong year.
    for year in (today_year, today_year + 1):
        marker = f"{year} FOMC Meetings"
        at = text.find(marker)
        if at < 0:
            continue
        next_heading = re.search(r"\b20\d{2} FOMC Meetings\b", text[at + len(marker):])
        end = at + len(marker) + next_heading.start() if next_heading else len(text)
        section = text[at + len(marker):end]
        pat = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\s*[-–]\s*(\d{1,2})\b", re.I)
        for match in pat.finditer(section):
            mon = months[match.group(1).lower()]
            day = int(match.group(3))
            try:
                # Statement is normally published after the second day of a scheduled meeting.
                local = datetime(year, mon, day, 14, 0)
                event_dt = eastern_local_to_utc(local)
            except ValueError:
                continue
            if now - timedelta(days=2) <= event_dt <= now + timedelta(days=400):
                events.append({"title": "FOMC decision / policy statement", "start": event_dt,
                               "source": "Federal Reserve", "high_impact": True,
                               "url": FOMC_URL})
    if not events:
        return [], False, "Calendrier FOMC non analysé ou aucune réunion dans la fenêtre prévue"
    return events, True, None


def fetch_bea_events(now: datetime) -> tuple[list[dict[str, Any]], bool, str | None]:
    try:
        html = http_get(BEA_URL, "text/html, */*").decode("utf-8", errors="replace")
    except SourceError as exc:
        return [], False, str(exc)
    parser = TextExtractor()
    parser.feed(html)
    events: list[dict[str, Any]] = []
    default_year = now.year
    # BEA schedule rows normally begin with e.g. "October 29 8:30 AM" and then the release title.
    month_pat = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    date_pat = re.compile(rf"^{month_pat}\s+(\d{{1,2}})(?:,\s*(\d{{4}}))?\s+(\d{{1,2}}):(\d{{2}})\s*(AM|PM)$", re.I)
    for row in parser.rows:
        if not row:
            continue
        date_text = " ".join(row[0].split())
        date_text = re.sub(r"\s+", " ", date_text).strip()
        match = date_pat.match(date_text)
        if not match:
            continue
        mon = month_map()[match.group(1).lower()]
        day = int(match.group(2))
        year = int(match.group(3) or default_year)
        hour = int(match.group(4)) % 12
        minute = int(match.group(5))
        if match.group(6).upper() == "PM":
            hour += 12
        title = " — ".join(x for x in row[1:] if x) or "Publication BEA"
        title = re.sub(r"\s+", " ", title).strip()
        try:
            event_dt = eastern_local_to_utc(datetime(year, mon, day, hour, minute))
        except ValueError:
            continue
        if now - timedelta(days=2) <= event_dt <= now + timedelta(days=60):
            important = any(k in title.lower() for k in ("personal income and outlays", "gross domestic product", "gdp", "trade in goods and services"))
            events.append({"title": title[:180], "start": event_dt, "source": "BEA", "high_impact": important,
                           "url": BEA_URL})
    # Require actual parsed events; don't mark a calendar valid just because the homepage loaded.
    if not events:
        return [], False, "Calendrier BEA téléchargé, mais aucune ligne de publication n'a été reconnue"
    return events, True, None


def event_to_blackout(event: dict[str, Any]) -> dict[str, Any]:
    event_time = event["start"]
    before = 15 if event["source"] == "BLS" else 20
    after = 30 if event["source"] == "BLS" else 90 if event["source"] == "Federal Reserve" else 45
    start = event_time - timedelta(minutes=before)
    end = event_time + timedelta(minutes=after)
    return {"start_ms": ms(start), "end_ms": ms(end), "title": f"{event['source']}: {event['title']}"[:120]}


def fetch_macro_news(now: datetime) -> tuple[list[dict[str, Any]], list[str], dict[str, bool]]:
    """Fetch a short headline list from official BLS/Federal Reserve RSS feeds."""
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    statuses: dict[str, bool] = {}
    for source, url in NEWS_FEEDS:
        try:
            raw = http_get(url, "application/rss+xml, application/atom+xml, application/xml, text/xml, */*")
            root = ET.fromstring(raw)
            feed_items = []
            for node in root.iter():
                tag = node.tag.rsplit("}", 1)[-1].lower()
                if tag in {"item", "entry"}:
                    feed_items.append(node)
            added = 0
            for node in feed_items:
                fields: dict[str, str] = {}
                for child in node.iter():
                    key = child.tag.rsplit("}", 1)[-1].lower()
                    val = (child.text or "").strip()
                    if val and key not in fields:
                        fields[key] = val
                    if key == "link" and child.attrib.get("href"):
                        fields.setdefault("link", child.attrib["href"])
                title = fields.get("title", "").strip()
                link = fields.get("link", "").strip()
                date_text = fields.get("pubdate") or fields.get("published") or fields.get("updated") or fields.get("date") or ""
                published = None
                if date_text:
                    try:
                        published = email.utils.parsedate_to_datetime(date_text)
                    except (TypeError, ValueError, OverflowError):
                        try:
                            published = datetime.fromisoformat(date_text.replace("Z", "+00:00"))
                        except ValueError:
                            published = None
                if published and published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                if not title or not link or not link.startswith("https://"):
                    continue
                description = fields.get("description", fields.get("summary", ""))[:300]
                relevance = _news_category(title, description)
                high_impact = relevance in {"Inflation", "Emploi", "Fed / politique monétaire"}
                items.append({
                    "title": title[:250], "source": source,
                    "date": published.astimezone(timezone.utc).isoformat() if published else None,
                    "relevance": relevance, "url": link, "bias": "NEUTRAL",
                    "description": description,
                    "high_impact": high_impact,
                })
                added += 1
                if added >= 8:
                    break
            statuses[source] = added > 0
            if added == 0:
                errors.append(source + " : flux RSS récupéré mais aucun titre lisible")
        except (SourceError, ET.ParseError) as exc:
            statuses[source] = False
            errors.append(source + " : " + str(exc)[:180])
    dedup: dict[str, dict[str, Any]] = {}
    for item in items:
        dedup.setdefault(item["url"], item)
    items = list(dedup.values())
    items.sort(key=lambda x: x.get("date") or "", reverse=True)
    return items[:20], errors, statuses



def _json_get(url: str) -> Any:
    raw = http_get(url, "application/json, text/json, */*")
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceError("Réponse JSON invalide") from exc


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _numeric_value(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip().replace(",", "")
    match = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)", text)
    if not match:
        return None
    try:
        result = float(match.group(0))
        return result if math.isfinite(result) else None
    except ValueError:
        return None


_NEWS_STOPWORDS = {
    "the", "and", "for", "from", "with", "that", "this", "into", "after", "before",
    "over", "under", "amid", "says", "said", "says", "new", "us", "u", "s", "a", "an",
    "of", "to", "in", "on", "at", "by", "as", "is", "are", "be", "will", "may",
    "de", "la", "le", "les", "des", "du", "et", "en", "au", "aux", "une", "un",
    "pour", "dans", "sur", "selon", "avec", "apres", "avant", "contre", "vers",
}


def _plain_text(value: Any) -> str:
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def _news_category(title: str, description: str = "") -> str:
    corpus = _plain_text(f"{title} {description}")
    if any(x in corpus for x in ("cpi", "ppi", "pce", "inflation", "consumer price", "producer price", "price index", "inflation expectation")):
        return "Inflation"
    if any(x in corpus for x in ("nonfarm payroll", "payroll", "employment situation", "jobless claims", "unemployment", "jolts", "wage growth", "labor market", "labour market")):
        return "Emploi"
    if any(x in corpus for x in ("federal reserve", "fed chair", "fed official", "fomc", "federal funds", "rate hike", "rate cut", "monetary policy", "interest rate decision", "powell", "waller", "musalem")):
        return "Fed / politique monétaire"
    if any(x in corpus for x in ("treasury", "real yield", "bond yield", "bond auction", "government bond", "10 year yield", "2 year yield", "10-year yield", "2-year yield")):
        return "Obligations / rendements"
    if any(x in corpus for x in ("brent", "wti", "crude oil", "oil price", "iran", "hormuz", "geopolit", "sanction", "war in", "energy supply")):
        return "Énergie / géopolitique"
    if any(x in corpus for x in ("gold", "xauusd", "bullion", "dollar index", "dxy", "us dollar", "greenback", "safe haven")):
        return "Gold / USD"
    if any(x in corpus for x in ("retail sales", "consumer sentiment", "consumer confidence", "manufacturing", "business activity", "pmi", "gdp", "gross domestic product", "economic growth")):
        return "Activité / consommation"
    return "Macroéconomie"


def _news_title_key(title: str) -> str:
    text = _plain_text(title)
    # Remove common publisher tails so the same wire story is not repeated with a source suffix.
    suffixes = (" fox news", " cnbc", " reuters", " investing com", " financialjuice", " marketwatch", " yahoo finance", " wsj")
    for suffix in suffixes:
        if text.endswith(suffix):
            text = text[:-len(suffix)].strip()
    tokens = [t for t in text.split() if t not in _NEWS_STOPWORDS and len(t) > 1]
    return " ".join(tokens)


def _same_news_story(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_url = str(left.get("url") or "").split("?", 1)[0].rstrip("/").casefold()
    right_url = str(right.get("url") or "").split("?", 1)[0].rstrip("/").casefold()
    if left_url and right_url and left_url == right_url:
        return True
    a = _news_title_key(left.get("title", ""))
    b = _news_title_key(right.get("title", ""))
    if not a or not b:
        return False
    if a == b:
        return True
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    wa, wb = set(a.split()), set(b.split())
    union = wa | wb
    overlap = len(wa & wb) / len(union) if union else 0.0
    return ratio >= 0.86 or (min(len(wa), len(wb)) >= 5 and overlap >= 0.78)



def _news_source_key(item: dict[str, Any]) -> str:
    """Normalize source identity by publisher/domain rather than RSS display label."""
    url = str(item.get("url") or "").strip()
    try:
        host = (urllib.parse.urlparse(url).hostname or "").casefold()
    except ValueError:
        host = ""
    host = host.removeprefix("www.")
    if host.endswith("federalreserve.gov"):
        return "federal reserve"
    if host.endswith("bls.gov"):
        return "bls"
    if host.endswith("bea.gov"):
        return "bea"
    if host.endswith("financialjuice.com"):
        return "financialjuice"
    if host.endswith("cnbc.com"):
        return "cnbc"
    if host.endswith("reuters.com"):
        return "reuters"
    if host.endswith("wsj.com"):
        return "wall street journal"
    if host.endswith("investing.com"):
        return "investing.com"
    return host or (_plain_text(item.get("source") or "unknown") or "unknown")

def _truncate_display(value: Any, limit: int) -> str:
    """Trim display text at a word boundary and signal truncation with an ellipsis."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    clipped = text[:max(1, limit - 1)].rstrip()
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip(" ,;:-") + "…"


def _news_epoch(item: dict[str, Any]) -> float:
    parsed = _parse_datetime(item.get("date"))
    return parsed.timestamp() if parsed else 0.0


def deduplicate_diversify_news(items: list[dict[str, Any]], limit: int = 20, now: datetime | None = None) -> list[dict[str, Any]]:
    """Deduplicate near-identical headlines, then rank for category/publisher diversity and recency."""
    now = now or utc_now()
    candidates = [dict(x) for x in items if isinstance(x, dict) and str(x.get("title") or "").strip()]
    candidates.sort(key=_news_epoch, reverse=True)
    unique: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for item in candidates:
        title = str(item.get("title") or "").strip()
        item["title"] = title[:250]
        url = str(item.get("url") or "").strip()
        url_key = url.split("?", 1)[0].rstrip("/").casefold()
        if url_key and url_key in seen_urls:
            continue
        duplicate = next((prior for prior in unique if _same_news_story(item, prior)), None)
        if duplicate:
            # Prefer an official/primary source for the same story when publication times are comparable.
            source = str(item.get("source") or "")
            prior_source = str(duplicate.get("source") or "")
            is_primary = source.startswith(("BLS", "Federal Reserve", "U.S. Treasury", "BEA"))
            prior_primary = prior_source.startswith(("BLS", "Federal Reserve", "U.S. Treasury", "BEA"))
            if is_primary and not prior_primary and _news_epoch(item) >= _news_epoch(duplicate) - 3600:
                unique[unique.index(duplicate)] = item
            continue
        if url_key:
            seen_urls.add(url_key)
        item["relevance"] = _news_category(title, str(item.get("description") or ""))
        item["bias"] = "NEUTRAL"  # Headlines describe context; they do not directly trigger a directional score.
        unique.append(item)

    # Greedy, transparent ranking: novelty of the macro channel/source matters, but recent stories stay preferred.
    remaining = unique[:]
    selected: list[dict[str, Any]] = []
    category_counts: dict[str, int] = {}
    source_counts: dict[str, int] = {}
    now_ts = now.timestamp()
    while remaining and len(selected) < max(1, limit):
        best_idx = 0
        best_score = float("-inf")
        for idx, item in enumerate(remaining):
            cat = str(item.get("relevance") or _news_category(item.get("title", "")))
            src = _news_source_key(item)
            age_hours = max(0.0, (now_ts - _news_epoch(item)) / 3600.0) if _news_epoch(item) else 240.0
            recency = 2.0 * math.exp(-age_hours / 72.0)
            category_n = category_counts.get(cat, 0)
            source_n = source_counts.get(src, 0)
            # Prefer one story per publisher/category while there are usable alternatives.
            # The penalties relax naturally when the feed has too few distinct items.
            category_bonus = 2.0 if category_n == 0 else (0.35 if category_n == 1 else (-1.8 if category_n == 2 else -3.2))
            source_bonus = 1.5 if source_n == 0 else (-1.0 if source_n == 1 else (-3.0 if source_n == 2 else -4.0))
            impact_bonus = 0.2 if item.get("high_impact") else 0.0
            score = recency + category_bonus + source_bonus + impact_bonus
            if score > best_score:
                best_score, best_idx = score, idx
        chosen = remaining.pop(best_idx)
        selected.append(chosen)
        cat = str(chosen.get("relevance") or _news_category(chosen.get("title", "")))
        src = _news_source_key(chosen)
        category_counts[cat] = category_counts.get(cat, 0) + 1
        source_counts[src] = source_counts.get(src, 0) + 1
    return selected


def _event_family(title: str) -> str:
    text = _plain_text(title)
    if any(x in text for x in ("core cpi", "cpi m m", "cpi y y", "consumer price index", "consumer prices")) or re.search(r"\bcpi\b", text):
        return "CPI américain"
    if any(x in text for x in ("ppi", "producer price index", "producer prices")):
        return "PPI américain"
    if any(x in text for x in ("pce", "personal income and outlays", "personal consumption expenditures")):
        return "PCE américain"
    if any(x in text for x in ("employment situation", "nonfarm payroll", "non farm payroll", "payrolls", "unemployment rate")):
        return "Emploi américain"
    if "jolts" in text or "job openings and labor turnover" in text:
        return "JOLTS"
    if any(x in text for x in ("fomc", "fed rate decision", "federal funds rate decision", "interest rate decision", "policy statement")):
        return "Décision de la Fed"
    if "gross domestic product" in text or re.search(r"\bgdp\b", text):
        return "PIB américain"
    if "retail sales" in text:
        return "Ventes au détail américaines"
    if "jobless claims" in text or "initial claims" in text:
        return "Inscriptions au chômage américaines"
    return ""


def _calendar_high_impact(title: str, importance: Any = None) -> bool:
    """Use event identity first; parse provider importance labels conservatively otherwise."""
    if _event_family(title):
        return True
    val = _plain_text(importance)
    return val in {"high", "3", "3 0", "very high", "red", "major"}


def build_blackout_windows(events: list[dict[str, Any]], limit: int = 20) -> list[dict[str, Any]]:
    """Build conservative blackout windows; merge same-release indicators and all overlapping intervals.

    Several independently named releases can have overlapping safety windows (for example
    CPI and real earnings at the same BLS release time). The Gate should receive their
    continuous union as one interval, while the title preserves the distinct release labels.
    """
    ordered = sorted((e for e in events if isinstance(e, dict) and isinstance(e.get("start"), datetime)), key=lambda e: e["start"])
    clusters: list[dict[str, Any]] = []
    for event in ordered:
        window = event_to_blackout(event)
        family = _event_family(str(event.get("title") or ""))
        event_key = _news_title_key(str(event.get("title") or "")) if not family else family
        group = None
        for candidate in reversed(clusters):
            same_family = bool(family) and candidate["family"] == family
            same_unknown_title = not family and not candidate["family"] and candidate.get("event_key") == event_key
            tolerance = 15 * 60 if family else 2 * 60
            if (same_family or same_unknown_title) and abs((event["start"] - candidate["event_time"]).total_seconds()) <= tolerance:
                group = candidate
                break
        if group is None:
            clusters.append({"family": family, "event_key": event_key, "event_time": event["start"], "start_ms": window["start_ms"],
                             "end_ms": window["end_ms"], "events": [event], "titles": [window["title"]]})
        else:
            group["start_ms"] = min(group["start_ms"], window["start_ms"])
            group["end_ms"] = max(group["end_ms"], window["end_ms"])
            group["events"].append(event)
            official = next((x for x in group["events"] if x.get("source") in {"BLS", "BEA", "Federal Reserve"}), None)
            preferred = official or group["events"][0]
            suffix = " (plusieurs indicateurs)" if len(group["events"]) > 1 else ""
            group["titles"] = [f"{preferred.get('source', 'Calendrier économique')}: {family}{suffix}"[:120]]
    windows = []
    for group in clusters:
        if "titles" not in group:
            group["titles"] = []
        if not group["titles"]:
            group["titles"] = [f"{group['events'][0].get('source', 'Calendrier économique')}: {group['events'][0].get('title', 'Publication économique')}"]
        windows.append({"start_ms": group["start_ms"], "end_ms": group["end_ms"], "titles": list(dict.fromkeys(group["titles"]))})
    windows.sort(key=lambda x: x["start_ms"])

    # Merge the true overlapping windows, regardless of publisher/family. This yields the
    # same blocked time as the unmerged intervals but avoids duplicate/overlapping UI cards.
    merged: list[dict[str, Any]] = []
    for window in windows:
        if not merged or int(window["start_ms"]) > int(merged[-1]["end_ms"]):
            merged.append({"start_ms": window["start_ms"], "end_ms": window["end_ms"], "titles": list(window["titles"])})
            continue
        prior = merged[-1]
        prior["end_ms"] = max(int(prior["end_ms"]), int(window["end_ms"]))
        for title in window["titles"]:
            if title not in prior["titles"]:
                prior["titles"].append(title)
    result = []
    for item in merged:
        # Keep titles short enough for the existing UI while signaling that multiple events overlap.
        labels = [str(t).strip() for t in item["titles"] if str(t).strip()]
        if len(labels) == 1:
            title = labels[0]
        else:
            clean_labels = []
            for label in labels:
                label = re.sub(r"\s+", " ", label).strip()
                # Source identity is visible in calendar cards; omit repeated publisher prefixes
                # in the merged Gate label so both distinct event names are retained.
                label = re.sub(r"^[^:]{1,45}:\s*", "", label, count=1)
                if label and label not in clean_labels:
                    clean_labels.append(label)
            title = "Fenêtre agrégée: " + " + ".join(clean_labels)
            title = _truncate_display(title, 120)
        result.append({"start_ms": item["start_ms"], "end_ms": item["end_ms"], "title": _truncate_display(title, 120)})
    return result[:max(1, limit)]


def _fetch_biquote_candles(symbol: str) -> dict[str, Any]:
    """Return daily close changes from the public BiQuote OHLC endpoint.

    These are third-party indicative market quotes, not exchange-certified prices.
    Open bars are excluded; no prices are interpolated or fabricated.
    """
    url = "https://biquote.io/api/" + urllib.parse.quote(symbol, safe="") + "/ohlc?" + urllib.parse.urlencode({"interval": "1d", "limit": 10})
    payload = _json_get(url)
    bars = payload.get("bars", []) if isinstance(payload, dict) else []
    normalized: list[dict[str, Any]] = []
    if isinstance(bars, list):
        for bar in bars:
            if not isinstance(bar, dict) or bar.get("isOpen") is True:
                continue
            close = _numeric_value(bar.get("close"))
            ts = _parse_datetime(bar.get("openTime"))
            if close is not None and close > 0 and ts:
                normalized.append({"close": close, "time": ts})
    normalized.sort(key=lambda r: r["time"])
    if len(normalized) < 2:
        return {"ok": False, "bars": len(normalized), "change_1d_pct": None, "change_5d_pct": None, "last_bar_at": normalized[-1]["time"].isoformat() if normalized else None}
    latest = normalized[-1]
    previous = normalized[-2]
    change_1d = (latest["close"] / previous["close"] - 1.0) * 100.0 if previous["close"] else None
    base = normalized[-6] if len(normalized) >= 6 else normalized[0]
    change_5d = (latest["close"] / base["close"] - 1.0) * 100.0 if base["close"] else None
    return {
        "ok": True,
        "bars": len(normalized),
        "last_close": latest["close"],
        "previous_close": previous["close"],
        "change_1d_pct": round(change_1d, 4) if change_1d is not None else None,
        "change_5d_pct": round(change_5d, 4) if change_5d is not None else None,
        "last_bar_at": latest["time"].isoformat(),
    }



def _fonda_h4_z_from_bars(bars: list[dict[str, Any]]) -> float | None:
    """Port exact de Bot.Fonda._z : EMA20/EMA50 et ATR14 sur bougies H4 clôturées."""
    normalized = [b for b in bars if isinstance(b, dict) and b.get("isOpen") is not True]
    normalized.sort(key=lambda b: str(b.get("openTime") or ""))
    if len(normalized) < 80:
        return None
    high = [_numeric_value(b.get("high")) for b in normalized]
    low = [_numeric_value(b.get("low")) for b in normalized]
    close = [_numeric_value(b.get("close")) for b in normalized]
    if any(v is None for v in high + low + close):
        return None
    h = [float(v) for v in high]
    l = [float(v) for v in low]
    c = [float(v) for v in close]

    tr: list[float] = []
    for i in range(len(c)):
        if i == 0:
            tr.append(h[i] - l[i])
        else:
            tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))

    def ewm(values: list[float], alpha: float) -> list[float]:
        out = [values[0]]
        for value in values[1:]:
            out.append(alpha * value + (1.0 - alpha) * out[-1])
        return out

    atr = ewm(tr, 1.0 / 14.0)
    ema20 = ewm(c, 2.0 / 21.0)
    ema50 = ewm(c, 2.0 / 51.0)
    a = atr[-1]
    if not math.isfinite(a) or a <= 0:
        return None

    def clip(value: float) -> float:
        return max(-1.0, min(1.0, value))

    score = 0.5 * clip((c[-1] - ema50[-1]) / (2.0 * a)) + 0.5 * clip((ema20[-1] - ema50[-1]) / a)
    return round(max(-1.0, min(1.0, score)), 6)


def _fetch_one_fonda_h4(
    key: str, symbols: list[str], now: datetime, market_state: str,
) -> tuple[str, dict[str, Any], list[str]]:
    """Récupère le FONDA H4 commun, sans utiliser les symboles MT5 de chaque compte."""
    errors: list[str] = []
    for symbol in symbols:
        try:
            url = "https://biquote.io/api/" + urllib.parse.quote(symbol, safe="") + "/ohlc?" + urllib.parse.urlencode({
                "interval": "4h", "limit": 180,
            })
            payload = _json_get(url)
            bars = payload.get("bars", []) if isinstance(payload, dict) else []
            if not isinstance(bars, list):
                raise SourceError("structure OHLC H4 inattendue")
            closed = [b for b in bars if isinstance(b, dict) and b.get("isOpen") is not True]
            closed.sort(key=lambda b: str(b.get("openTime") or ""))
            score = _fonda_h4_z_from_bars(closed)
            if score is None:
                raise SourceError("moins de 80 bougies H4 clôturées ou OHLC invalide")
            last_open = _parse_datetime(closed[-1].get("openTime"))
            if last_open is None:
                raise SourceError("horodatage H4 absent")
            last_close = last_open + timedelta(hours=4)
            age_hours = (now - last_close).total_seconds() / 3600.0
            is_closed = str(market_state or "").upper() == "CLOSED"
            max_age_hours = 96.0 if is_closed else 8.0
            if age_hours < -2.0 or age_hours > max_age_hours:
                raise SourceError("bougie H4 périmée (âge %.1f h, max %.0f h)" % (age_hours, max_age_hours))
            return key, {
                "available": True,
                "score": score,
                "symbol": symbol,
                "provider": "BiQuote shared H4 OHLC (mid-price; feed MT5/CFD indicatif)",
                "history_as_of": last_close.isoformat(),
                "age_hours": round(max(0.0, age_hours), 2),
                "method": "50% (Close - EMA50)/(2*ATR14) + 50% (EMA20 - EMA50)/ATR14",
                "market_state": str(market_state or "unknown").upper(),
            }, errors
        except (SourceError, KeyError, TypeError, ValueError) as exc:
            errors.append("%s H4: %s" % (symbol, str(exc)[:150]))
    return key, {
        "available": False, "score": None, "attempted_symbols": symbols,
        "provider": "BiQuote shared H4 OHLC",
    }, errors


def _grouped_surprise_sum(
    sums: dict[str, float], used: dict[str, list[dict[str, Any]]], families: tuple[str, ...],
) -> float | None:
    """None lorsqu'aucune surprise publiée n'existe dans ces familles; zéro signifie vraiment in-line."""
    if not any(used.get(family) for family in families):
        return None
    return sum(sums.get(family, 0.0) for family in families)



def _fetch_one_biquote_asset(key: str, label: str, symbols: list[str], now: datetime) -> tuple[str, dict[str, Any], list[str]]:
    errors: list[str] = []
    for symbol in symbols:
        try:
            url = "https://biquote.io/api/" + urllib.parse.quote(symbol, safe="") + "?allowStale=true"
            payload = _json_get(url)
            if not isinstance(payload, dict):
                raise SourceError("structure de cotation inattendue")
            mid = _numeric_value(payload.get("mid"))
            bid = _numeric_value(payload.get("bid"))
            ask = _numeric_value(payload.get("ask"))
            price = mid if mid is not None and mid > 0 else ((bid + ask) / 2.0 if bid is not None and ask is not None and bid > 0 and ask > 0 else None)
            if price is None:
                raise SourceError(str(payload.get("message") or "aucun prix valide")[:160])
            asof = _parse_datetime(payload.get("lastQuoteAt") or payload.get("timestamp"))
            age_seconds = _numeric_value(payload.get("quoteAgeSeconds"))
            if asof:
                age_seconds = max(0.0, (now - asof).total_seconds())
            market_state = str(payload.get("marketState") or "unknown").lower()
            if age_seconds is not None and age_seconds < 0:
                age_seconds = None
            candles: dict[str, Any] = {"ok": False, "change_1d_pct": None, "change_5d_pct": None, "last_bar_at": None}
            candle_error = None
            try:
                candles = _fetch_biquote_candles(symbol)
            except (SourceError, KeyError, TypeError, ValueError) as exc:
                candle_error = str(exc)[:140]
            day_change = _numeric_value(payload.get("dayDiffPercent"))
            if market_state != "open":
                # The provider explicitly says a closed-market day-change belongs to a finished session.
                day_change = None
            quote_age_hours = round(age_seconds / 3600.0, 2) if age_seconds is not None else None
            quote_max_age_hours = 72
            quote_fresh = bool(age_seconds is not None and age_seconds <= quote_max_age_hours * 3600)
            candle_asof = _parse_datetime(candles.get("last_bar_at"))
            candle_age_days = (now.date() - candle_asof.date()).days if candle_asof else None
            trend_fresh = bool(candles.get("ok") and candle_age_days is not None and 0 <= candle_age_days <= 4 and candles.get("change_5d_pct") is not None)
            out = {
                "label": label,
                "symbol": symbol,
                "provider": "BiQuote (cotation indicative provenant d'un flux broker/CFD; non officiel)",
                "source_detail": str(payload.get("source") or "BiQuote API"),
                "price": round(price, 6),
                "bid": bid,
                "ask": ask,
                "currency": "USD" if key in {"gold", "brent", "wti"} else "index points",
                "as_of": asof.isoformat() if asof else None,
                "age_hours": quote_age_hours,
                "market_state": market_state.upper(),
                "provider_stale": bool(payload.get("stale", False)),
                "quote_fresh_within_72h": quote_fresh,
                "change_1d_pct": round(day_change, 4) if day_change is not None else candles.get("change_1d_pct"),
                "change_5d_pct": candles.get("change_5d_pct"),
                "history_as_of": candles.get("last_bar_at"),
                "history_age_calendar_days": candle_age_days,
                "trend_available": bool(trend_fresh),
                "available": True,
                "warning": "Cotation indicative; heure/état du marché affichés. Ne pas traiter comme flux d'exchange licencié.",
            }
            if candle_error:
                out["history_error"] = candle_error
            return key, out, errors
        except (SourceError, KeyError, TypeError, ValueError) as exc:
            errors.append(f"{symbol}: {str(exc)[:140]}")
    return key, {"label": label, "available": False, "provider": "BiQuote public API", "attempted_symbols": symbols}, errors


def fetch_biquote_market(now: datetime) -> tuple[dict[str, Any], list[str]]:
    """Fetch XAUUSD, DXY, Brent and WTI snapshots and daily changes without API keys."""
    candidates = {
        "gold": ("Gold spot XAUUSD", ["XAUUSD"]),
        "dxy": ("US Dollar Index (provider symbol DXY)", ["DXY", "USDX"]),
        "brent": ("Brent crude indicative quote", ["UKOIL", "BRENT", "XBRUSD"]),
        "wti": ("WTI crude indicative quote", ["USOIL", "WTI", "XTIUSD"]),
    }
    quotes: dict[str, Any] = {}
    errors: list[str] = []
    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_fetch_one_biquote_asset, key, label, symbols, now) for key, (label, symbols) in candidates.items()]
        for future in as_completed(futures):
            try:
                key, quote, quote_errors = future.result()
                quotes[key] = quote
                errors.extend([f"Cotation {key}: {e}" for e in quote_errors[-3:]])
            except Exception as exc:
                errors.append(f"Cotation marché : {exc.__class__.__name__}: {str(exc)[:160]}")
    for key in candidates:
        quotes.setdefault(key, {"label": candidates[key][0], "available": False, "provider": "BiQuote public API"})
    return quotes, errors


def fetch_biquote_calendar(now: datetime) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Supplement official BLS/FOMC/BEA schedules with actual/forecast market consensus fields."""
    start = (now - timedelta(days=10)).date().isoformat() + "T00:00:00Z"
    end = (now + timedelta(days=14)).date().isoformat() + "T23:59:59Z"
    url = "https://biquote.io/api/calendar?" + urllib.parse.urlencode({"from": start, "to": end, "countries": "US", "importance": "medium", "limit": 200})
    try:
        payload = _json_get(url)
        if not isinstance(payload, list):
            raise SourceError("structure calendrier inattendue")
        rows: list[dict[str, Any]] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            dt = _parse_datetime(item.get("time"))
            if not dt:
                continue
            name = str(item.get("name") or item.get("title") or "Publication US")[:180]
            actual = item.get("actual")
            forecast = item.get("forecast")
            previous = item.get("previous")
            actual_num = _numeric_value(actual)
            forecast_num = _numeric_value(forecast)
            has_surprise = actual is not None and forecast is not None and actual_num is not None and forecast_num is not None
            direction = "ABOVE_FORECAST" if has_surprise and actual_num > forecast_num else ("BELOW_FORECAST" if has_surprise and actual_num < forecast_num else ("IN_LINE" if has_surprise else None))
            lower = name.lower()
            channel = "Croissance / activité"
            if any(k in lower for k in ("cpi", "ppi", "pce", "inflation", "price index", "consumer prices", "producer prices", "pce price")):
                channel = "Inflation"
            elif any(k in lower for k in ("nonfarm", "payroll", "employment", "jobless", "unemployment", "claims", "jolts", "wage", "earnings")):
                channel = "Emploi / salaires"
            elif any(k in lower for k in ("fed", "fomc", "interest rate", "federal funds")):
                channel = "Fed / taux"
            rows.append({
                "id": str(item.get("id") or item.get("eventId") or "")[:100],
                "name": name,
                "time": dt.isoformat(),
                "country": str(item.get("countryCode") or "US"),
                "importance": str(item.get("importance") or "unknown").lower(),
                "high_impact": _calendar_high_impact(name, item.get("importance")),
                "unit": str(item.get("unit") or "")[:30],
                "multiplier": str(item.get("multiplier") or "")[:30],
                "actual": str(actual)[:80] if actual is not None else None,
                "forecast": str(forecast)[:80] if forecast is not None else None,
                "previous": str(previous)[:80] if previous is not None else None,
                "actual_numeric": actual_num,
                "forecast_numeric": forecast_num,
                "surprise": direction,
                "surprise_difference": round(actual_num - forecast_num, 8) if has_surprise else None,
                "surprise_available": bool(has_surprise),
                "channel": channel,
                "source": "BiQuote calendar aggregator (verify against official release)",
                "source_url": str(item.get("sourceUrl") or "")[:250],
                "time_mode": str(item.get("timeMode") or "exact"),
            })
        return rows, True, None
    except (SourceError, KeyError, TypeError, ValueError) as exc:
        return [], False, "Calendrier économique avec consensus (BiQuote) : " + str(exc)[:180]


def fetch_biquote_news() -> tuple[list[dict[str, Any]], bool, str | None]:
    url = "https://biquote.io/api/news/market?" + urllib.parse.urlencode({"language": "en", "country": "US", "maxResults": 30})
    try:
        payload = _json_get(url)
        if not isinstance(payload, list):
            raise SourceError("structure actualités inattendue")
        rows: list[dict[str, Any]] = []
        relevant_terms = ("gold", "xau", "dollar", "dxy", "treasury", "yield", "fed", "fomc", "inflation", "cpi", "ppi", "pce", "payroll", "jobs", "claims", "oil", "iran", "geopolit", "rate", "bond", "econom")
        for item in payload:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            url_value = str(item.get("url") or "").strip()
            if not title or not url_value.startswith("https://"):
                continue
            desc = str(item.get("description") or "").strip()
            corpus = (title + " " + desc).lower()
            if not any(word in corpus for word in relevant_terms):
                continue
            published = _parse_datetime(item.get("publishedDate"))
            lower = corpus
            category = _news_category(title, desc)
            rows.append({
                "title": title[:180],
                "source": str(item.get("publisher") or "BiQuote news aggregator")[:100],
                "provider": "BiQuote market-news aggregator",
                "date": published.isoformat() if published else None,
                "relevance": category,
                "url": url_value[:350],
                "bias": "NEUTRAL",
                "description": desc[:180],
                "high_impact": category in {"Inflation", "Fed / politique monétaire", "Obligations / rendements", "Emploi"},
            })
        rows.sort(key=lambda x: x.get("date") or "", reverse=True)
        return rows[:25], True, None
    except (SourceError, KeyError, TypeError, ValueError) as exc:
        return [], False, "Actualités agrégées : " + str(exc)[:180]


def _macro_summary(quotes: dict[str, Any], rate_metrics: dict[str, Any], news: list[dict[str, Any]], quality: str) -> dict[str, Any]:
    gold = quotes.get("gold", {})
    dxy = quotes.get("dxy", {})
    brent = quotes.get("brent", {})
    wti = quotes.get("wti", {})
    real_bps = rate_metrics.get("real_10y_change_5_observations_bps")
    nominal_bps = rate_metrics.get("nominal_10y_change_5_observations_bps")
    gold_change = gold.get("change_1d_pct")
    dxy_change = dxy.get("change_1d_pct")
    dxy_5d = dxy.get("change_5d_pct")
    gold_text = (f"Gold/XAUUSD indicatif à {gold['price']:,.2f} USD/oz" if gold.get("available") and gold.get("price") is not None else "Cotation Gold indisponible")
    if gold_change is not None:
        gold_text += f" ({gold_change:+.2f} % sur la dernière séance disponible)"
    usd_text = "DXY indisponible"
    if dxy.get("available") and dxy.get("price") is not None:
        usd_text = f"DXY indicatif à {dxy['price']:.3f}"
        if dxy_change is not None:
            usd_text += f" ({dxy_change:+.2f} % sur la dernière séance)"
        elif dxy_5d is not None:
            usd_text += f" ({dxy_5d:+.2f} % sur environ cinq clôtures)"
        if dxy.get("market_state") == "CLOSED":
            usd_text += "; marché fermé, pas de variation intraday interprétée"
    real_text = "taux réel 10 ans indisponible"
    if rate_metrics.get("real_10y_latest"):
        real_text = f"taux réel 10 ans {rate_metrics['real_10y_latest']['value']:.2f} %"
        if real_bps is not None:
            real_text += f", variation sur cinq observations {real_bps:+.1f} pb"
    nominal_text = "taux nominaux indisponibles"
    if rate_metrics.get("nominal_latest"):
        nr = rate_metrics["nominal_latest"]
        nominal_text = f"US 2Y {nr['two_year']:.2f} % / US 10Y {nr['ten_year']:.2f} %"
        if nominal_bps is not None:
            nominal_text += f" (10Y sur cinq observations {nominal_bps:+.1f} pb)"
    cross_asset = "Lecture cross-asset non confirmée : certaines données sont absentes ou non synchronisées."
    if gold.get("available") and dxy.get("available") and real_bps is not None:
        g_up = gold_change is not None and gold_change > 0.1
        g_down = gold_change is not None and gold_change < -0.1
        d_down = (dxy_change is not None and dxy_change < -0.1) or (dxy_change is None and dxy_5d is not None and dxy_5d < -0.2)
        d_up = (dxy_change is not None and dxy_change > 0.1) or (dxy_change is None and dxy_5d is not None and dxy_5d > 0.2)
        real_down = real_bps < -2
        real_up = real_bps > 2
        if g_up and d_down and real_down:
            cross_asset = "Confluence récente plus favorable à Gold : prix en hausse, dollar en repli et taux réels en baisse. Cela reste une confirmation descriptive, pas un signal d'entrée."
        elif g_down and d_up and real_up:
            cross_asset = "Pression cross-asset cohérente : Gold en baisse, dollar en hausse et taux réels en hausse. Cela reste descriptif, sans signal de vente."
        elif (g_up and (d_up or real_up)) or (g_down and (d_down or real_down)):
            cross_asset = "Divergence entre Gold et au moins un moteur macro : éviter de présenter le mouvement comme une confirmation complète."
        else:
            cross_asset = "Les moteurs macro restent mixtes ou les variations sont trop faibles pour parler de confluence directionnelle nette."
    oil_bits = []
    for label, item in (("Brent", brent), ("WTI", wti)):
        if item.get("available") and item.get("price") is not None:
            line = f"{label} indicatif {item['price']:.2f} USD"
            if item.get("change_1d_pct") is not None:
                line += f" ({item['change_1d_pct']:+.2f} % dernière séance)"
            oil_bits.append(line)
    oil_text = "; ".join(oil_bits) if oil_bits else "Cours du pétrole indisponibles"
    if quality == "VALID":
        quality_text = "Couverture requise validée; certaines cotations restent indicatives et non synchronisées avec les taux quotidiens."
    elif quality == "DEGRADED":
        quality_text = "Données partielles ou de fraîcheur insuffisante : ne pas traiter le biais comme une confirmation complète."
    else:
        quality_text = "Données macro centrales indisponibles : aucun biais exploitable."
    latest_news = []
    for item in news[:5]:
        label = f"{item.get('source')}: {item.get('title')}"
        if item.get("date"):
            label = f"{item['date'][:16]} UTC — " + label
        latest_news.append(label[:300])
    return {
        "briefing": f"{gold_text}. {usd_text}. {nominal_text}; {real_text}. {cross_asset}",
        "gold": gold_text,
        "usd": usd_text,
        "rates": nominal_text + "; " + real_text,
        "oil": oil_text,
        "cross_asset": cross_asset,
        "quality": quality_text,
        "news_headlines": latest_news,
        "methodology": "Ordre de lecture : publication réelle vs consensus vérifiable → anticipations de Fed (si disponibles) → US 2Y → US 10Y → taux réels → DXY → Gold. Cotations intraday et rendements officiels quotidiens sont horodatés séparément.",
        "fed_pricing": "Probabilités Fed non calculées par ce moteur : une API CME FedWatch licenciée est nécessaire pour une source de prix du marché vérifiable. Aucune probabilité n'est inventée.",
    }


def fetch_sources(config: dict[str, Any], now: datetime) -> dict[str, Any]:
    results: dict[str, Any] = {"errors": [], "sources": {}}
    year = now.year
    nominal_rows: list[dict[str, Any]] = []
    real: list[dict[str, Any]] = []
    try:
        nominal = fetch_treasury("daily_treasury_yield_curve", ("BC_2YEAR", "BC_2_YEAR", "2YEAR"), year)
        nominal10 = fetch_treasury("daily_treasury_yield_curve", ("BC_10YEAR", "BC_10_YEAR", "10YEAR"), year)
        if nominal and nominal10:
            n2_by_date = {r["date"]: r["value"] for r in nominal}
            n10_by_date = {r["date"]: r["value"] for r in nominal10}
            common = sorted(set(n2_by_date) & set(n10_by_date))
            nominal_rows = [{"date": d, "two_year": n2_by_date[d], "ten_year": n10_by_date[d]} for d in common]
        real = fetch_treasury("daily_treasury_real_yield_curve", ("TC_10YEAR", "TC_10_YEAR", "BC_10YEAR", "10YEAR"), year)
        results["sources"]["treasury_nominal"] = {"ok": bool(nominal_rows), "rows": nominal_rows[-12:]}
        results["sources"]["treasury_real"] = {"ok": bool(real), "rows": real[-12:]}
        if not nominal_rows:
            results["errors"].append("Aucune série nominale Trésor exploitable (2 ans/10 ans)")
        if not real:
            results["errors"].append("Aucune série de taux réel à 10 ans exploitable")
    except SourceError as exc:
        results["sources"]["treasury_nominal"] = {"ok": False, "rows": []}
        results["sources"]["treasury_real"] = {"ok": False, "rows": []}
        results["errors"].append("Trésor américain : " + str(exc))
        nominal_rows = []
        real = []

    dollar_rows: list[dict[str, Any]] = []
    try:
        start_date = now.date() - timedelta(days=60)
        dollar_rows = fred_observations(str(config.get("fred_api_key", "")).strip(), str(config.get("fred_dollar_series", "DTWEXBGS")).strip(), start_date)
        results["sources"]["dollar_broad_fred"] = {"ok": len(dollar_rows) >= 6, "rows": dollar_rows[-12:]}
        if len(dollar_rows) < 6:
            results["errors"].append("FRED : moins de six observations de dollar large disponibles")
    except SourceError as exc:
        results["sources"]["dollar_broad_fred"] = {"ok": False, "rows": []}
        results["errors"].append("Dollar large / FRED : " + str(exc))

    # Market snapshots and trends from the public, no-key BiQuote API.
    quotes, quote_errors = fetch_biquote_market(now)
    results["market_quotes"] = quotes
    results["sources"]["market_quotes_biquote"] = {"ok": bool(quotes.get("gold", {}).get("available") and quotes.get("dxy", {}).get("available")), "assets": {k: bool(v.get("available")) for k, v in quotes.items()}}
    results["errors"].extend(quote_errors[:8])

    bls_events, bls_ok, bls_error = fetch_bls_events(now)
    fomc_events, fomc_ok, fomc_error = fetch_fomc_events(now)
    bea_events, bea_ok, bea_error = fetch_bea_events(now)
    for label, ok, err in (("BLS", bls_ok, bls_error), ("FOMC", fomc_ok, fomc_error), ("BEA", bea_ok, bea_error)):
        results["sources"]["calendar_" + label.lower()] = {"ok": ok}
        if err:
            results["errors"].append(label + " calendrier : " + err)

    biquote_calendar, biquote_calendar_ok, biquote_calendar_error = fetch_biquote_calendar(now)
    results["economic_calendar"] = biquote_calendar
    results["sources"]["calendar_biquote_actual_forecast"] = {"ok": biquote_calendar_ok, "rows": len(biquote_calendar)}
    if biquote_calendar_error:
        results["errors"].append(biquote_calendar_error)

    news_items, news_errors, news_status = fetch_macro_news(now)
    biquote_news, biquote_news_ok, biquote_news_error = fetch_biquote_news()
    # Combine official BLS/Fed RSS with the public market-news aggregator, then remove near-duplicates
    # and prefer a mix of publishers and macro channels instead of a single-source burst.
    all_news = deduplicate_diversify_news(news_items + biquote_news, limit=20, now=now)
    results["news_items"] = all_news
    results["news_errors"] = news_errors + ([biquote_news_error] if biquote_news_error else [])
    results["sources"]["news_feeds"] = news_status
    results["sources"]["news_biquote_aggregator"] = {"ok": biquote_news_ok, "items": len(biquote_news)}
    results["errors"].extend([e for e in news_errors[:4]])

    events = bls_events + fomc_events + bea_events
    for item in biquote_calendar:
        dt = _parse_datetime(item.get("time"))
        if dt:
            events.append({
                "title": item.get("name", "Publication économique US"),
                "source": "BiQuote calendrier agrégé",
                "start": dt,
                "high_impact": bool(item.get("high_impact") or _calendar_high_impact(item.get("name", ""), item.get("importance"))),
                "official": False,
                "actual": item.get("actual"),
                "forecast": item.get("forecast"),
                "previous": item.get("previous"),
            })
    events.sort(key=lambda x: x["start"])
    dedup: dict[tuple[str, str], dict[str, Any]] = {}
    for event in events:
        dedup[(str(event.get("title", "")), event["start"].isoformat())] = event
    events = sorted(dedup.values(), key=lambda x: x["start"])
    results["events"] = events
    results["calendar_complete"] = bls_ok and fomc_ok and bea_ok
    results["sources"]["news_feeds"] = news_status
    results["sources"]["news_biquote_aggregator"] = {"ok": biquote_news_ok, "items": len(biquote_news)}
    results["rates_rows"] = nominal_rows
    results["real_rows"] = real
    results["dollar_rows"] = dollar_rows
    results["news_items"] = all_news[:20]
    return results

def compact_source_status(sources: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key, value in sources.items():
        if not isinstance(value, dict):
            compact[key] = value
            continue
        result = {k: v for k, v in value.items() if k != "rows"}
        rows = value.get("rows")
        if isinstance(rows, list):
            result["rows_count"] = len(rows)
            if rows and isinstance(rows[-1], dict):
                result["latest_row_date"] = rows[-1].get("date")
        elif isinstance(rows, int):
            result["rows_count"] = rows
        compact[key] = result
    return compact



def _canonical_calendar_display_rows(
    all_events: list[dict[str, Any]],
    calendar_rows: list[dict[str, Any]],
    start_min: datetime,
    start_max: datetime,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Create one aligned event list for the count, detailed releases and compact report.

    Detailed aggregator indicators (e.g. CPI m/m, Core CPI m/m and CPI y/y) are retained.
    A broad official calendar heading for the same event family and release time is omitted
    from the display list to avoid counting the same release twice. Official events remain
    in the verification and blackout inputs.
    """
    rows: list[dict[str, Any]] = []
    aggregator_rows: list[dict[str, Any]] = []
    for item in calendar_rows if isinstance(calendar_rows, list) else []:
        if not isinstance(item, dict):
            continue
        dt = _parse_datetime(item.get("time"))
        if not dt or dt < start_min or dt > start_max:
            continue
        name = str(item.get("name") or "Publication US").strip()[:180]
        if not name:
            continue
        high = bool(item.get("high_impact") or _calendar_high_impact(name, item.get("importance")))
        row = {
            "name": name, "time": dt.isoformat(),
            "importance": str(item.get("importance") or ("high" if high else "unknown"))[:24],
            "actual": item.get("actual"), "forecast": item.get("forecast"), "previous": item.get("previous"),
            "surprise": item.get("surprise"), "channel": str(item.get("channel") or _news_category(name))[:60],
            "source": str(item.get("source") or "BiQuote calendar aggregator")[:70],
            "time_mode": str(item.get("time_mode") or "exact")[:20],
            "source_url": str(item.get("source_url") or "")[:240],
            "high_impact": high, "start_ms": ms(dt),
        }
        rows.append(row)
        aggregator_rows.append(row)

    # Add upcoming/active official events not already represented by detail-level aggregator rows.
    for event in all_events if isinstance(all_events, list) else []:
        if not isinstance(event, dict) or not isinstance(event.get("start"), datetime):
            continue
        dt = event["start"]
        if dt < start_min or dt > start_max:
            continue
        source = str(event.get("source") or "Calendrier officiel")
        if source == "BiQuote calendrier agrégé":
            continue  # its richer representation was already added above
        title = str(event.get("title") or "Publication économique US").strip()[:180]
        family = _event_family(title)
        if family and any(
            _event_family(str(row.get("name") or "")) == family
            and abs((_parse_datetime(row.get("time")) - dt).total_seconds()) <= 15 * 60
            for row in aggregator_rows if _parse_datetime(row.get("time")) is not None
        ):
            continue
        high = bool(event.get("high_impact") or _calendar_high_impact(title))
        rows.append({
            "name": title, "time": dt.isoformat(),
            "importance": "high" if high else "unknown",
            "actual": event.get("actual"), "forecast": event.get("forecast"), "previous": event.get("previous"),
            "surprise": None, "channel": _news_category(title), "source": source[:70],
            "time_mode": "exact", "source_url": str(event.get("url") or "")[:240],
            "high_impact": high, "start_ms": ms(dt),
        })

    # Exact duplicate rows from alternative feeds should not inflate the public counter.
    rows.sort(key=lambda row: (str(row.get("time") or ""), str(row.get("name") or "")))
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (_plain_text(row.get("name")), str(row.get("time")))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique[:max(0, limit)]

def compute_report(config: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    now = now or utc_now()
    src = fetch_sources(config, now)
    _LAST_SRC["src"] = src  # v1.3 : réutilisé par compute_report_v13 (évite un second téléchargement)
    nominal_rows = src.get("rates_rows", [])
    real_rows = src.get("real_rows", [])
    dollar_rows = src.get("dollar_rows", [])
    quotes = src.get("market_quotes", {})
    # DTWEXBGS is the Fed's broad dollar index and the release series is updated on a less-than-daily schedule.
    # A 14-calendar-day tolerance avoids falsely labelling a normal publication gap as an outage.
    max_rate_age = int(config.get("rate_max_age_calendar_days", 5))
    configured_dollar_age = int(config.get("dollar_max_age_calendar_days", 14))
    max_dollar_age = max(14, configured_dollar_age)
    quote_max_age_hours = max(24, int(config.get("market_quote_max_age_hours", 72)))

    nominal_latest = nominal_rows[-1] if nominal_rows else None
    real_latest = real_rows[-1] if real_rows else None
    dollar_latest = dollar_rows[-1] if dollar_rows else None
    rate_asof = parse_date(nominal_latest.get("date")) if nominal_latest else None
    real_asof = parse_date(real_latest.get("date")) if real_latest else None
    dollar_asof = parse_date(dollar_latest.get("date")) if dollar_latest else None
    rate_age = (now.date() - rate_asof).days if rate_asof else None
    real_age = (now.date() - real_asof).days if real_asof else None
    dollar_age = (now.date() - dollar_asof).days if dollar_asof else None

    broad_change = change_over_observations(dollar_rows, 5)
    n_change = change_over_observations([{"date": r["date"], "value": r["ten_year"]} for r in nominal_rows], 5)
    r_change = change_over_observations(real_rows, 5)
    broad_d_pct = None
    if broad_change and broad_change["previous"]:
        broad_d_pct = (broad_change["latest"] / broad_change["previous"] - 1.0) * 100.0
    nominal_bps = n_change["absolute_change"] * 100.0 if n_change else None
    real_bps = r_change["absolute_change"] * 100.0 if r_change else None

    core_rates_ok = bool(nominal_latest and real_latest and rate_age is not None and 0 <= rate_age <= max_rate_age and real_age is not None and 0 <= real_age <= max_rate_age)
    dollar_quote = quotes.get("dxy", {})
    gold_quote = quotes.get("gold", {})
    def quote_has_recent_trend(quote: dict[str, Any]) -> bool:
        age_hours = quote.get("age_hours")
        quote_fresh = age_hours is not None and age_hours <= quote_max_age_hours
        return bool(quote.get("available") and (quote.get("trend_available") or quote_fresh))
    dxy_quote_has_move = dollar_quote.get("change_5d_pct") is not None or dollar_quote.get("change_1d_pct") is not None
    dxy_quote_ok = quote_has_recent_trend(dollar_quote) and dxy_quote_has_move
    broad_dollar_ok = bool(dollar_latest and dollar_age is not None and 0 <= dollar_age <= max_dollar_age and broad_change)
    dollar_ok = dxy_quote_ok or broad_dollar_ok
    if dxy_quote_ok and dollar_quote.get("change_5d_pct") is not None:
        scoring_dollar_change_pct = dollar_quote.get("change_5d_pct")
        scoring_dollar_source = "BiQuote DXY, variation d'environ cinq clôtures (flux indicatif)"
    elif dxy_quote_ok and dollar_quote.get("change_1d_pct") is not None:
        scoring_dollar_change_pct = dollar_quote.get("change_1d_pct")
        scoring_dollar_source = "BiQuote DXY, variation dernière séance (flux indicatif)"
    else:
        scoring_dollar_change_pct = broad_d_pct if broad_dollar_ok else None
        scoring_dollar_source = "FRED DTWEXBGS, indice large du dollar (pas le DXY)" if broad_dollar_ok else "indisponible"

    calendar_ok = bool(src.get("calendar_complete"))
    gold_age_hours = gold_quote.get("age_hours")
    gold_quote_ok = bool(gold_quote.get("available") and gold_quote.get("price") is not None and gold_age_hours is not None and gold_age_hours <= quote_max_age_hours)
    any_core = bool(nominal_latest or real_latest or dollar_latest or gold_quote.get("available"))
    if not any_core:
        quality = "UNAVAILABLE"
    elif core_rates_ok and dollar_ok and gold_quote_ok and calendar_ok:
        quality = "VALID"
    else:
        quality = "DEGRADED"

    usd_score = dollar_component(scoring_dollar_change_pct) if dollar_ok else 0
    rate_score = rate_component(real_bps, nominal_bps) if core_rates_ok else 0
    releases_score = 0  # Release surprise is displayed separately; it is not silently mapped to a Gold score.
    context_score = 0
    score = int(clamp(usd_score + rate_score + releases_score + context_score, -100, 100))
    if score >= 20:
        bias = "BULL"
    elif score <= -20:
        bias = "BEAR"
    else:
        bias = "NEUTRAL"
    confidence = round(min(85.0, 25.0 + 0.60 * abs(score)), 1) if quality == "VALID" else None

    active_cutoff = now - timedelta(minutes=30)
    high_events = [e for e in src.get("events", []) if e.get("high_impact") and e["start"] >= active_cutoff]
    blackouts = build_blackout_windows(high_events, limit=20)
    def recent(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        return {k: v for k, v in row.items() if k != "source"}

    rates_metrics = {
        "nominal_latest": nominal_latest,
        "real_10y_latest": recent(real_latest),
        "nominal_10y_change_5_observations_bps": round(nominal_bps, 3) if nominal_bps is not None else None,
        "real_10y_change_5_observations_bps": round(real_bps, 3) if real_bps is not None else None,
    }
    news_items = src.get("news_items", [])[:12]
    calendar_rows = src.get("economic_calendar", [])
    surprises = [e for e in calendar_rows if e.get("surprise_available")]
    surprises.sort(key=lambda x: x.get("time") or "", reverse=True)
    recent_surprises = []
    for e in surprises[:4]:
        recent_surprises.append({k: e.get(k) for k in (
            "name", "time", "importance", "unit", "actual", "forecast", "previous",
            "surprise", "surprise_difference", "channel", "source", "source_url"
        )})
    # One canonical event list feeds the displayed count, cards and compact report.
    # The 14-day display horizon matches the public consensus calendar request.
    upcoming_calendar = [e for e in calendar_rows if _parse_datetime(e.get("time")) is not None and _parse_datetime(e.get("time")) >= now]
    upcoming_calendar.sort(key=lambda x: x.get("time") or "")
    upcoming_release_details = _canonical_calendar_display_rows(
        src.get("events", []), calendar_rows, now, now + timedelta(days=14), limit=6
    )
    active_release_details = _canonical_calendar_display_rows(
        src.get("events", []), calendar_rows, active_cutoff, now + timedelta(minutes=30), limit=6
    )
    upcoming_event_count = len(upcoming_release_details)
    upcoming_high_impact_count = sum(1 for e in upcoming_release_details if e.get("high_impact"))

    def quote_view(quote: dict[str, Any]) -> dict[str, Any]:
        keys = ("label", "symbol", "provider", "source_detail", "price", "bid", "ask", "currency", "as_of", "age_hours", "market_state", "provider_stale", "change_1d_pct", "change_5d_pct", "history_as_of", "history_age_calendar_days", "trend_available", "available", "warning")
        return {k: quote.get(k) for k in keys if k in quote}
    quote_views = {k: quote_view(v) for k, v in quotes.items()}

    usd_metric_latest = dollar_latest
    usd_metric_source = "FRED / Federal Reserve H.10 broad nominal dollar index (DTWEXBGS; not ICE DXY)"
    usd_metric_change = broad_d_pct
    usd_metric_age = dollar_age
    if dxy_quote_ok:
        usd_metric_latest = {"value": dollar_quote.get("price"), "date": dollar_quote.get("as_of"), "source": "BiQuote DXY indicative quote"}
        usd_metric_source = "BiQuote DXY indicative quote (provider reports a broker/CFD feed)"
        usd_metric_change = dollar_quote.get("change_5d_pct") if dollar_quote.get("change_5d_pct") is not None else dollar_quote.get("change_1d_pct")
        usd_metric_age = dollar_quote.get("age_hours")

    driver_metrics = {
        "method": "Transparent heuristic macro score. Market quotes and news are descriptive; not a trained or statistically calibrated forecasting model.",
        "score_horizon": "Dollar: approximately five available daily closes when provided; rates: five official observations (not necessarily five calendar days).",
        "dollar": {
            "source": usd_metric_source,
            "scoring_source": scoring_dollar_source,
            "series_id": str(config.get("fred_dollar_series", "DTWEXBGS")),
            "latest": recent(usd_metric_latest) if isinstance(usd_metric_latest, dict) and "source" in usd_metric_latest else (recent(usd_metric_latest) if usd_metric_latest else None),
            "age_calendar_days": usd_metric_age if not dxy_quote_ok else None,
            "change_5_observations_pct": round(usd_metric_change, 4) if usd_metric_change is not None else None,
            "score_for_gold": usd_score,
            "available": bool(dollar_ok),
            "true_dxy_quote_available": bool(dxy_quote_ok),
            "broad_usd_fred_available": bool(broad_dollar_ok),
        },
        "rates": {
            "source": "U.S. Treasury Daily Interest Rate XML feed (nominal and real yields; daily observations)",
            "nominal_latest": nominal_latest,
            "real_10y_latest": recent(real_latest),
            "nominal_10y_change_5_observations_bps": round(nominal_bps, 3) if nominal_bps is not None else None,
            "real_10y_change_5_observations_bps": round(real_bps, 3) if real_bps is not None else None,
            "nominal_age_calendar_days": rate_age, "real_age_calendar_days": real_age,
            "score_for_gold": rate_score, "available": bool(core_rates_ok),
        },
        "market_quotes": quote_views,
        "calendar": {
            "BLS": src["sources"].get("calendar_bls", {}).get("ok", False),
            "FOMC": src["sources"].get("calendar_fomc", {}).get("ok", False),
            "BEA": src["sources"].get("calendar_bea", {}).get("ok", False),
            "BiQuote_actual_forecast": src["sources"].get("calendar_biquote_actual_forecast", {}).get("ok", False),
            "complete": calendar_ok,
            # `upcoming_high_impact_count` is retained as a compatibility field for the current UI tile
            # labelled "Publications à venir"; it therefore carries the total upcoming event count.
            "upcoming_release_count": upcoming_event_count,
            "upcoming_high_impact_count": upcoming_event_count,
            "verified_upcoming_high_impact_count": upcoming_high_impact_count,
            "active_release_count": len(active_release_details),
            "blackout_window_count": len(blackouts),
        },
        "economic_surprise_count": len(recent_surprises),
        "fed_pricing": {"available": False, "reason": "Probabilités FedWatch/CME non calculées : nécessite une source de données de taux de marché dont l'accès est vérifiable. Le moteur ne fabrique pas de probabilités."},
        "news_count": len(news_items),
        "source_errors": src.get("errors", [])[:15],
    }
    display_news = []
    for item in news_items[:6]:
        display_news.append({
            "title": _truncate_display(item.get("title"), 170),
            "source": str(item.get("source") or "")[:80],
            "date": item.get("date"),
            "relevance": str(item.get("relevance") or "")[:80],
            "url": str(item.get("url") or "")[:300],
            "description": str(item.get("description") or "")[:150],
            "high_impact": bool(item.get("high_impact", False)),
            "bias": "NEUTRAL",
        })
    narrative = _macro_summary(quotes, rates_metrics, news_items, quality)
    display = {
        "macro": {
            "summary": narrative["briefing"],
            "bias": bias,
            "confidence": confidence,
            "confluence_score": score,
            "quality": quality,
        },
        "macro_report": {
            "title": "GOLD / XAUUSD — Recap macro FONDA IMARA",
            "generated_at_utc": now.isoformat(),
            "timezone": str(config.get("display_timezone", "Europe/Lisbon")),
            "briefing": narrative["briefing"],
            "sections": [
                {"title": "Gold / XAUUSD", "text": narrative["gold"]},
                {"title": "USD / DXY", "text": narrative["usd"]},
                {"title": "US 2Y / US 10Y / taux réels", "text": narrative["rates"]},
                {"title": "Pétrole et risque énergétique", "text": narrative["oil"]},
                {"title": "Lecture cross-asset", "text": narrative["cross_asset"]},
                {"title": "Anticipations de Fed", "text": narrative["fed_pricing"]},
                {"title": "Qualité des données", "text": narrative["quality"]},
                {"title": "Ordre de lecture", "text": narrative["methodology"]},
            ],
            "news_headlines": narrative["news_headlines"][:3],
            "next_us_releases": [{k: e.get(k) for k in ("name", "time", "importance", "actual", "forecast", "previous", "surprise", "channel", "source", "time_mode")} for e in upcoming_release_details],
            "disclaimer": "Pas de signal BUY/SELL. Biais descriptif basé sur des règles transparentes. Les cotations BiQuote sont indicatives et les heures des marchés peuvent différer des observations quotidiennes du Trésor.",
        },
        "market": {
            "gold_spot": quote_views.get("gold", {}),
            "dxy": quote_views.get("dxy", {}),
            "brent": quote_views.get("brent", {}),
            "wti": quote_views.get("wti", {}),
            "nominal_2y": {"value": nominal_latest.get("two_year") if nominal_latest else None, "as_of": nominal_latest.get("date") if nominal_latest else None, "source": "U.S. Treasury"},
            "nominal_10y": {"value": nominal_latest.get("ten_year") if nominal_latest else None, "as_of": nominal_latest.get("date") if nominal_latest else None, "source": "U.S. Treasury"},
            "real_10y": {"value": real_latest.get("value") if real_latest else None, "as_of": real_latest.get("date") if real_latest else None, "source": "U.S. Treasury real-yield curve"},
            "broad_usd_index": {"value": dollar_latest.get("value") if dollar_latest else None, "as_of": dollar_latest.get("date") if dollar_latest else None, "source": "FRED DTWEXBGS; broad USD, not DXY"},
        },
        "news": display_news,
        "economic_surprises": recent_surprises,
        "active_releases": [{"title": e["name"], "source": e["source"], "start_ms": e["start_ms"], "high_impact": e["high_impact"]} for e in active_release_details],
        "upcoming_releases": [{"title": e["name"], "source": e["source"], "start_ms": e["start_ms"], "high_impact": e["high_impact"]} for e in upcoming_release_details],
        "calendar_scope": "BLS + FOMC + BEA officiels pour vérifier les horaires; calendrier BiQuote uniquement en complément pour consensus/réel/précédent, à recouper avec la publication officielle.",
        "calendar_failures": [x for x in src.get("errors", []) if "calendrier" in x.lower()],
        "news_failures": src.get("news_errors", [])[:12],
        "quality_notes": src.get("errors", [])[:15],
        "source_status": compact_source_status(src.get("sources", {})),
    }
    return {
        "schema_version": 1,
        "analysis_id": f"fonda-imara-{ms(now)}",
        "symbol": "XAUUSD",
        "bias": bias,
        "created_at_ms": ms(now),
        "valid_until_ms": ms(now + timedelta(minutes=45)),
        "confidence": confidence,
        "confluence_score": float(score),
        "data_quality": quality,
        "rule_version": VERSION,
        "components": {
            "dollar": float(usd_score),
            "rates": float(rate_score),
            "releases": float(releases_score),
            "context": float(context_score),
        },
        "driver_metrics": driver_metrics,
        "display": display,
        "calendar_verified": bool(calendar_ok),
        "blackouts": blackouts,
        "_local_diagnostics": {"source_results": src.get("sources", {}), "errors": src.get("errors", [])},
    }

def _bridge_payload(report: dict[str, Any], max_bytes: int = 15_500) -> tuple[dict[str, Any], bytes]:
    """Build a size-bounded payload while preserving IMARA's nested display schema.

    Calendar cards live under display, while blackout windows live at the report root.
    Counts are recalculated after every compacting pass so no counter describes rows that
    have been removed from the payload.
    """
    body = json.loads(json.dumps({k: v for k, v in report.items() if not k.startswith("_")}, ensure_ascii=False))
    display = body.get("display") if isinstance(body.get("display"), dict) else {}
    body["display"] = display
    drivers = body.get("driver_metrics") if isinstance(body.get("driver_metrics"), dict) else {}
    body["driver_metrics"] = drivers
    macro_report = display.get("macro_report") if isinstance(display.get("macro_report"), dict) else {}
    if macro_report:
        display["macro_report"] = macro_report

    def shrink(container: dict[str, Any], key: str, limit: int) -> None:
        value = container.get(key)
        if isinstance(value, list) and len(value) > limit:
            container[key] = value[:limit]

    def sync_calendar_payload() -> None:
        cal = drivers.get("calendar") if isinstance(drivers.get("calendar"), dict) else None
        upcoming = display.get("upcoming_releases") if isinstance(display.get("upcoming_releases"), list) else []
        detailed = macro_report.get("next_us_releases") if isinstance(macro_report.get("next_us_releases"), list) else []
        if isinstance(display.get("upcoming_releases"), list) and isinstance(macro_report.get("next_us_releases"), list):
            shared_n = min(len(upcoming), len(detailed))
            display["upcoming_releases"] = upcoming[:shared_n]
            macro_report["next_us_releases"] = detailed[:shared_n]
            upcoming = display["upcoming_releases"]
        active = display.get("active_releases") if isinstance(display.get("active_releases"), list) else []
        blackouts = body.get("blackouts") if isinstance(body.get("blackouts"), list) else []
        if cal is not None:
            cal["upcoming_release_count"] = len(upcoming)
            # Backward compatibility: the current UI uses this field for the general upcoming-publications tile.
            cal["upcoming_high_impact_count"] = len(upcoming)
            cal["verified_upcoming_high_impact_count"] = sum(
                1 for row in upcoming if isinstance(row, dict) and row.get("high_impact")
            )
            cal["active_release_count"] = len(active)
            cal["blackout_window_count"] = len(blackouts)

    def encoded() -> bytes:
        sync_calendar_payload()
        return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def slim_quotes(mapping: Any, emergency: bool = False) -> None:
        if not isinstance(mapping, dict):
            return
        keep = {"label", "symbol", "provider", "price", "currency", "as_of", "age_hours", "market_state",
                "change_1d_pct", "change_5d_pct", "available", "provider_stale", "warning"}
        if emergency:
            keep = {"label", "symbol", "price", "currency", "as_of", "available", "market_state", "change_1d_pct"}
        for _, quote in list(mapping.items()):
            if isinstance(quote, dict):
                for qkey in list(quote):
                    if qkey not in keep:
                        quote.pop(qkey, None)
                for field, cap in (("label", 55), ("symbol", 30), ("provider", 50), ("currency", 20), ("market_state", 16), ("warning", 70)):
                    if isinstance(quote.get(field), str):
                        quote[field] = quote[field][:cap]

    # Drop debug-only content, which remains available in local diagnostic mode.
    for key in ("calendar_failures", "news_failures", "quality_notes"):
        display.pop(key, None)
    display.pop("calendar_scope", None)  # the report disclaimer already explains source limits
    if isinstance(display.get("source_status"), dict):
        display["source_status"] = {
            k: {field: val for field, val in v.items() if field in {"ok", "rows_count", "latest_row_date", "items", "assets"}}
            if isinstance(v, dict) else v
            for k, v in display["source_status"].items()
        }
    if isinstance(drivers.get("source_errors"), list):
        drivers["source_errors"] = [str(x)[:120] for x in drivers["source_errors"][:3]]

    # Default display is capped but still includes the six nearest releases, market quotes and recap sections.
    for key, limit in (("news", 5), ("economic_surprises", 3), ("active_releases", 6), ("upcoming_releases", 6)):
        shrink(display, key, limit)
    shrink(body, "blackouts", 12)
    shrink(macro_report, "news_headlines", 3)
    shrink(macro_report, "next_us_releases", 6)
    for item in display.get("news", []) if isinstance(display.get("news"), list) else []:
        if isinstance(item, dict):
            for field, cap in (("title", 155), ("source", 50), ("relevance", 45), ("url", 220), ("description", 100)):
                if isinstance(item.get(field), str):
                    item[field] = _truncate_display(item[field], cap) if field == "title" else item[field][:cap]
            item.pop("description", None)  # already summarized in the macro report; save wire bytes
    for section in macro_report.get("sections", []) if isinstance(macro_report.get("sections"), list) else []:
        if isinstance(section, dict) and isinstance(section.get("text"), str):
            section["text"] = section["text"][:350]
    if isinstance(macro_report.get("briefing"), str):
        macro_report["briefing"] = macro_report["briefing"][:650]
    slim_quotes(drivers.get("market_quotes"))
    slim_quotes(display.get("market"))
    raw = encoded()
    if len(raw) <= max_bytes:
        return body, raw

    # Pass two: retain diverse headlines and nearest calendar items, shorten prose further.
    for key, limit in (("news", 4), ("economic_surprises", 2), ("active_releases", 4), ("upcoming_releases", 4)):
        shrink(display, key, limit)
    shrink(body, "blackouts", 8)
    shrink(macro_report, "news_headlines", 2)
    shrink(macro_report, "next_us_releases", 4)
    if isinstance(macro_report.get("briefing"), str):
        macro_report["briefing"] = macro_report["briefing"][:450]
    for section in macro_report.get("sections", []) if isinstance(macro_report.get("sections"), list) else []:
        if isinstance(section, dict) and isinstance(section.get("text"), str):
            section["text"] = section["text"][:220]
    display.pop("source_status", None)
    raw = encoded()
    if len(raw) <= max_bytes:
        return body, raw

    # Pass three: compact repeated narrative and low-priority rows, never the report identity/score/quality.
    for key, limit in (("news", 2), ("economic_surprises", 1), ("active_releases", 3), ("upcoming_releases", 3)):
        shrink(display, key, limit)
    shrink(body, "blackouts", 6)
    shrink(macro_report, "news_headlines", 1)
    shrink(macro_report, "next_us_releases", 3)
    if isinstance(macro_report.get("sections"), list):
        macro_report["sections"] = macro_report["sections"][:5]
    if isinstance(macro_report.get("briefing"), str):
        macro_report["briefing"] = macro_report["briefing"][:320]
    if isinstance(macro_report.get("disclaimer"), str):
        macro_report["disclaimer"] = macro_report["disclaimer"][:140]
    slim_quotes(drivers.get("market_quotes"), emergency=True)
    slim_quotes(display.get("market"), emergency=True)
    raw = encoded()
    if len(raw) <= max_bytes:
        return body, raw

    # Final safety fallback: keep only frontend-used fields, with aligned calendar rows and accurate counters.
    for key in ("source_status", "calendar_failures", "news_failures", "quality_notes", "calendar_scope"):
        display.pop(key, None)
    macro = display.get("macro") if isinstance(display.get("macro"), dict) else {}
    display["macro"] = {k: macro.get(k) for k in ("summary", "bias", "confidence", "confluence_score", "quality") if k in macro}
    if isinstance(display.get("news"), list):
        display["news"] = [{k: item.get(k) for k in ("title", "source", "date", "relevance", "url", "high_impact", "bias") if k in item}
                            for item in display["news"][:2] if isinstance(item, dict)]
    if isinstance(display.get("economic_surprises"), list):
        display["economic_surprises"] = [{k: item.get(k) for k in ("name", "time", "importance", "actual", "forecast", "previous", "surprise", "source") if k in item}
                                          for item in display["economic_surprises"][:1] if isinstance(item, dict)]
    if isinstance(display.get("active_releases"), list):
        display["active_releases"] = [{k: item.get(k) for k in ("title", "source", "start_ms", "high_impact") if k in item}
                                       for item in display["active_releases"][:2] if isinstance(item, dict)]
    if isinstance(display.get("upcoming_releases"), list):
        display["upcoming_releases"] = [{k: item.get(k) for k in ("title", "source", "start_ms", "high_impact") if k in item}
                                         for item in display["upcoming_releases"][:3] if isinstance(item, dict)]
    if isinstance(macro_report.get("next_us_releases"), list):
        macro_report["next_us_releases"] = [{k: item.get(k) for k in ("name", "time", "importance", "actual", "forecast", "previous") if k in item}
                                             for item in macro_report["next_us_releases"][:3] if isinstance(item, dict)]
    raw = encoded()
    if len(raw) > max_bytes:
        raise SourceError(f"Rapport toujours trop volumineux après compactage: {len(raw)} octets (limite bridge {max_bytes})")
    return body, raw

def send_report(report: dict[str, Any]) -> dict[str, Any]:
    host = load_json(HOST_CONFIG_PATH, {}) or {}
    secret = str(host.get("secret", ""))
    if len(secret) < 32:
        raise SourceError("Secret FONDA local absent/invalide dans fonda-host.json")
    body, raw = _bridge_payload(report)
    url = f"http://127.0.0.1:8787/fonda/{secret}"
    req = urllib.request.Request(url, data=raw, method="POST", headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return {"http_status": response.status, "response": payload, "bytes": len(raw)}
    except Exception as exc:
        raise SourceError(f"Envoi à IMARA impossible: {exc.__class__.__name__}: {exc}") from exc


def describe_report(report: dict[str, Any]) -> None:
    print("\n=== FONDA IMARA — DIAGNOSTIC ===")
    print("Version          :", report["rule_version"])
    print("Instrument       :", report["symbol"])
    print("Biais Gold       :", {"BULL": "HAUSSIER", "BEAR": "BAISSIER", "NEUTRAL": "NEUTRE"}[report["bias"]])
    print("Score confluence :", f"{report['confluence_score']:+.0f}/100")
    print("Confiance        :", f"{report['confidence']} %" if report["confidence"] is not None else "Non calculée (qualité différente de VALID)")
    print("Qualité          :", report["data_quality"])
    print("Calendrier officiel validé :", "OUI" if report["calendar_verified"] else "NON")
    metrics = report["driver_metrics"]
    usd = metrics["dollar"]
    rates = metrics["rates"]
    latest = usd.get("latest") or {}
    print(f"Dollar           : disponible={usd['available']}; source={usd.get('scoring_source')}; dernière valeur={latest.get('value')}; variation utilisée={usd.get('change_5_observations_pct')} %; score Gold={usd['score_for_gold']:+d}")
    n = rates.get("nominal_latest")
    r = rates.get("real_10y_latest")
    print(f"Taux nominaux    : date={n.get('date') if n else 'n/d'}; US 2Y={n.get('two_year') if n else 'n/d'} %; US 10Y={n.get('ten_year') if n else 'n/d'} %; variation 10Y={rates.get('nominal_10y_change_5_observations_bps')} pb")
    print(f"Taux réel 10 ans : date={r.get('date') if r else 'n/d'}; valeur={r.get('value') if r else 'n/d'} %; variation={rates.get('real_10y_change_5_observations_bps')} pb; score Gold={rates['score_for_gold']:+d}")
    quotes = metrics.get("market_quotes", {})
    for key in ("gold", "dxy", "brent", "wti"):
        q = quotes.get(key, {})
        if q.get("available"):
            variation = q.get("change_1d_pct")
            change_text = f"; variation séance={variation:+.2f} %" if variation is not None else ""
            print(f"{q.get('label', key)} : {q.get('price')} {q.get('currency')}; état={q.get('market_state')}; âge={q.get('age_hours')} h{change_text}; source={q.get('source_detail')}")
        else:
            print(f"{key.upper()} : indisponible")
    cal = metrics["calendar"]
    print("Calendriers      :", ", ".join(f"{k}={'OK' if v else 'ABSENT/ERREUR'}" for k, v in cal.items() if k in {"BLS", "FOMC", "BEA", "BiQuote_actual_forecast"}))
    surprises = report.get("display", {}).get("economic_surprises", [])
    if surprises:
        print("Surprises économiques récentes (agrégateur; à recouper) :")
        for item in surprises[:5]:
            print(f" - {item.get('name')}: réel={item.get('actual')} / consensus={item.get('forecast')} → {item.get('surprise')}")
    news_sources = report.get("_local_diagnostics", {}).get("source_results", {}).get("news_feeds", {})
    if news_sources:
        print("Flux RSS officiels:", ", ".join(f"{k}={'OK' if v else 'indisponible'}" for k, v in news_sources.items()))
    if report.get("blackouts"):
        print("Fenêtres de blocage:", len(report["blackouts"]))
    errors = report.get("_local_diagnostics", {}).get("errors", [])
    if errors:
        print("\nPoints à surveiller :")
        for error in errors[:15]:
            print(" -", error)
    print("\nRecap macro :", report.get("display", {}).get("macro_report", {}).get("briefing", "n/d"))
    print("Méthode : règles transparentes; pas de BUY/SELL; données tierces indicatives et pas de probabilité Fed inventée.")


def report_send_allowed(report: dict[str, Any], config: dict[str, Any]) -> tuple[bool, str]:
    if report.get("data_quality") == "UNAVAILABLE":
        return False, "données macro centrales indisponibles"
    if report.get("data_quality") == "DEGRADED" and not config.get("send_degraded_reports", False):
        return False, "rapport dégradé et send_degraded_reports=false"
    if not report.get("calendar_verified"):
        return False, "calendrier économique non validé"
    return True, "OK"


# ======================================================================================
# FONDA v1.3 — AJOUTS : module EUR, calendrier US + zone euro, scoring des surprises,
# publication vers Supabase (app mobile IMARA Capital).
#
# Rien ci-dessous ne modifie le score Gold v1.2.5 ni le payload du bridge IMARA local :
# les résultats v1.3 vivent dans report["_v13"] (clé privée, exclue du bridge).
# Principe inchangé : aucune donnée inventée. Source indisponible => pilier absent (None).
# ======================================================================================
ECB_YC_URL = "https://data-api.ecb.europa.eu/service/data/YC/{key}?lastNObservations=15&format=csvdata"
ECB_YC_SERIES = {
    "two_year": "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y",
    "ten_year": "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y",
}
# Mêmes créneaux et mêmes poids que l'app mobile (lib/fonda_logic.dart).
V13_SLOTS = (("morning", 0, 7, 45), ("midday", 1, 14, 0), ("evening", 2, 20, 0))
V13_PILLAR_WEIGHTS = {
    "usd": {"fed": 30, "inflation": 20, "labor": 20, "yields": 20, "risk": 10},
    "eur": {"ecb": 30, "hicp": 20, "growth": 20, "spread": 20, "risk": 10},
    "gold": {"real": 35, "usd": 25, "haven": 20, "flows": 10, "cb": 10},
    "gbp": {"policy": 25, "inflation": 20, "labor": 15, "growth": 15, "spread": 15, "risk": 10},
    "jpy": {"policy": 25, "inflation": 20, "labor": 15, "growth": 15, "spread": 15, "risk": 10},
}
# Auto only when a release has an actual value and a verified consensus value.
V13_AUTO_PILLARS = {
    "usd": ("inflation", "labor", "yields"),
    "eur": ("hicp", "growth", "spread"),
    "gold": ("real", "usd"),
    "gbp": ("inflation", "labor", "growth"),
    "jpy": ("inflation", "labor", "growth"),
}


def _v13_bucket(x: float | None, strong: float, mild: float) -> int | None:
    """Valeur -2..+2 selon deux seuils (symétriques). None si la mesure est absente."""
    if x is None:
        return None
    if x >= strong:
        return 2
    if x >= mild:
        return 1
    if x <= -strong:
        return -2
    if x <= -mild:
        return -1
    return 0


def _v13_has(text: str, words: tuple[str, ...]) -> bool:
    padded = f" {text} "
    return any(f" {w} " in padded for w in words)


def _surprise_family(name: str) -> tuple[str, int, float] | None:
    """(famille, polarité pour la devise, échelle relative) ; None si polarité inconnue (on ne devine pas)."""
    t = _plain_text(name)
    if _v13_has(t, ("unemployment rate", "jobless claims", "initial claims", "continuing claims",
                    "claimant count", "jobless", "unemployment")):
        return ("labor", -1, 0.10)
    if _v13_has(t, ("cpi", "ppi", "pce", "hicp", "inflation", "consumer prices", "producer prices", "price index")):
        return ("inflation", +1, 0.25)
    if _v13_has(t, ("nonfarm", "payroll", "payrolls", "employment change", "employment rate", "employment",
                    "adp", "average hourly earnings", "average weekly earnings", "average earnings", "cash earnings",
                    "labor earnings", "labour earnings", "wage", "wages", "jolts", "job openings",
                    "job vacancies", "labor force", "labour force")):
        return ("labor", +1, 0.20)
    if _v13_has(t, ("gdp", "gross domestic product", "retail sales", "pmi", "ism", "industrial production",
                    "durable goods", "consumer confidence", "consumer sentiment", "zew", "ifo", "business climate",
                    "sentix", "factory orders", "household spending", "household expenditure",
                    "machinery orders", "tankan")):
        return ("growth", +1, 0.20)
    return None


def _surprise_value(actual: float, forecast: float, previous: float | None, rel_scale: float) -> float:
    """Surprise normalisée dans [-1, 1] (heuristique : à calibrer, pas un z-score historique)."""
    base = max(abs(forecast), abs(previous) if previous is not None else 0.0, 0.2)
    return math.tanh((actual - forecast) / (rel_scale * base))


def _surprise_sums(rows: list[dict[str, Any]], now: datetime, half_life_hours: float, lookback_days: int) -> tuple[dict[str, float], dict[str, list[dict[str, Any]]]]:
    """Somme pondérée (importance x décroissance) des surprises par famille.

    Une même publication (CPI m/m + Core CPI + CPI y/y) ne compte qu'une fois : on garde la plus forte.
    """
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for e in rows:
        if not e.get("surprise_available"):
            continue
        dt = _parse_datetime(e.get("time"))
        if not dt or dt > now:
            continue
        age_h = (now - dt).total_seconds() / 3600.0
        if age_h > lookback_days * 24:
            continue
        fam = _surprise_family(str(e.get("name") or ""))
        if not fam:
            continue
        family, polarity, rel = fam
        z = _surprise_value(float(e["actual_numeric"]), float(e["forecast_numeric"]), _numeric_value(e.get("previous")), rel)
        importance = str(e.get("importance") or "").lower()
        imp_w = 1.0 if (e.get("high_impact") or importance == "high") else (0.5 if importance == "medium" else 0.3)
        w = imp_w * (0.5 ** (age_h / max(1.0, half_life_hours)))
        contribution = w * polarity * z
        key = (family, dt.replace(second=0, microsecond=0).isoformat())
        entry = {"name": str(e.get("name"))[:90], "time": dt.isoformat(), "actual": e.get("actual"), "forecast": e.get("forecast"),
                 "surprise_z": round(z, 3), "weight": round(w, 3), "contribution": round(contribution, 3), "family": family}
        if key not in best or abs(contribution) > abs(best[key]["contribution"]):
            best[key] = entry
    sums = {"inflation": 0.0, "labor": 0.0, "growth": 0.0}
    used: dict[str, list[dict[str, Any]]] = {"inflation": [], "labor": [], "growth": []}
    for entry in best.values():
        sums[entry["family"]] += entry["contribution"]
        used[entry["family"]].append(entry)
    for fam in used:
        used[fam].sort(key=lambda x: x["time"], reverse=True)
    return sums, used


def _pillar_from_surprise(total: float) -> int:
    s = math.tanh(total)
    if abs(s) >= 0.55:
        return 2 if s > 0 else -2
    if abs(s) >= 0.20:
        return 1 if s > 0 else -1
    return 0


def fetch_ecb_yields() -> tuple[list[dict[str, Any]], bool, str | None]:
    """Courbe des taux zone euro (AAA, spot) 2 ans / 10 ans via l'ECB Data Portal (public, sans clé)."""
    series: dict[str, dict[str, float]] = {}
    try:
        for name, key in ECB_YC_SERIES.items():
            raw = http_get(ECB_YC_URL.format(key=key), "text/csv, */*")
            obs: dict[str, float] = {}
            for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
                d = parse_date(row.get("TIME_PERIOD"))
                v = parse_float(row.get("OBS_VALUE"))
                if d and v is not None:
                    obs[d.isoformat()] = v
            if not obs:
                raise SourceError(f"série {name} vide")
            series[name] = obs
    except (SourceError, UnicodeDecodeError, csv.Error) as exc:
        return [], False, "BCE (courbe des taux zone euro) : " + str(exc)[:180]
    dates = sorted(set(series["two_year"]) | set(series["ten_year"]))
    rows = [{"date": d, "two_year": series["two_year"].get(d), "ten_year": series["ten_year"].get(d),
             "source": "ECB Data Portal (euro area AAA spot curve)"} for d in dates]
    return rows, True, None


def _normalize_calendar_country(raw_code: Any, requested_countries: str) -> str | None:
    """Map provider country aliases without silently assigning unknown countries to EU."""
    aliases = {
        "GB": "GB", "UK": "GB", "GBR": "GB", "UNITED KINGDOM": "GB",
        "JP": "JP", "JPN": "JP", "JAPAN": "JP",
        "EU": "EU", "EA": "EU", "EMU": "EU", "EURO AREA": "EU",
        "DE": "EU", "FR": "EU", "IT": "EU", "ES": "EU",
        "NL": "EU", "BE": "EU", "AT": "EU", "IE": "EU", "PT": "EU",
    }
    code = str(raw_code or "").strip().upper()
    mapped = aliases.get(code)
    requested = {part.strip().upper() for part in str(requested_countries or "").split(",") if part.strip()}
    if mapped == "GB" and requested.intersection({"GB", "UK", "GBR"}):
        return "GB"
    if mapped == "JP" and requested.intersection({"JP", "JPN", "JAPAN"}):
        return "JP"
    if mapped == "EU" and requested.intersection({"EU", "DE", "FR", "IT", "ES", "NL", "BE", "AT", "IE", "PT"}):
        return "EU"
    return None


def fetch_eu_calendar(now: datetime, countries: str) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Calendrier pays (zone euro, Royaume-Uni ou Japon) avec réel / consensus / précédent."""
    start = (now - timedelta(days=10)).date().isoformat() + "T00:00:00Z"
    end = (now + timedelta(days=14)).date().isoformat() + "T23:59:59Z"
    url = "https://biquote.io/api/calendar?" + urllib.parse.urlencode({"from": start, "to": end, "countries": countries, "importance": "medium", "limit": 200})
    try:
        payload = _json_get(url)
        if not isinstance(payload, list):
            raise SourceError("structure calendrier inattendue")
        rows: list[dict[str, Any]] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            raw_code = item.get("countryCode") or item.get("country") or item.get("country_code")
            country = _normalize_calendar_country(raw_code, countries)
            if country is None:
                continue
            dt = _parse_datetime(item.get("time"))
            if not dt:
                continue
            name = str(item.get("name") or item.get("title") or "Publication zone euro")[:180]
            actual, forecast, previous = item.get("actual"), item.get("forecast"), item.get("previous")
            a_num, f_num = _numeric_value(actual), _numeric_value(forecast)
            has = a_num is not None and f_num is not None
            importance = str(item.get("importance") or "unknown").lower()
            rows.append({
                "name": name, "time": dt.isoformat(), "country": country, "source_country": str(raw_code or "")[:12].upper(),
                "importance": importance, "high_impact": bool(_calendar_high_impact(name, item.get("importance"))),
                "actual": str(actual)[:80] if actual is not None else None,
                "forecast": str(forecast)[:80] if forecast is not None else None,
                "previous": str(previous)[:80] if previous is not None else None,
                "actual_numeric": a_num, "forecast_numeric": f_num,
                "surprise_available": bool(has),
                "source": "BiQuote calendar aggregator (verify against official release)",
            })
        return rows, bool(rows), None if rows else "aucune publication dans la fenêtre"
    except (SourceError, KeyError, TypeError, ValueError) as exc:
        return [], False, "Calendrier pays (BiQuote) : " + str(exc)[:180]


def _v13_calendar_row(row: dict[str, Any], country: str) -> dict[str, Any] | None:
    dt = _parse_datetime(row.get("time"))
    title = str(row.get("name") or "").strip()[:180]
    if not dt or not title:
        return None
    importance = str(row.get("importance") or "").lower()
    impact = "high" if row.get("high_impact") else (importance if importance in ("low", "medium", "high") else "medium")
    def text(key: str) -> str | None:
        v = row.get(key)
        return str(v)[:80] if v is not None and str(v) != "" else None
    return {"event_time": dt.isoformat(), "country": country, "title": title, "impact": impact,
            "forecast": text("forecast"), "previous": text("previous"), "actual": text("actual")}


def _v13_slot(config: dict[str, Any], now: datetime) -> tuple[str, int, str]:
    tz_name = str(config.get("display_timezone", "Europe/Lisbon"))
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc
    local = now.astimezone(tz)
    chosen = V13_SLOTS[0]
    for slot in V13_SLOTS:
        if (local.hour, local.minute) >= (slot[2], slot[3]):
            chosen = slot
    return chosen[0], chosen[1], local.date().isoformat()


def _build_fonda_technical_mapping(
    dxy_h4: dict[str, Any], xau_h4: dict[str, Any], eur_h4: dict[str, Any],
    gbp_h4: dict[str, Any], jpy_h4: dict[str, Any], eurjpy_h4: dict[str, Any],
) -> tuple[dict[str, float | None], dict[str, dict[str, Any]], str]:
    """Map each tradable instrument to its own H4 score; keep DXY as USD context."""
    feeds = {
        "usd": dxy_h4, "eur": eur_h4, "gold": xau_h4, "xauusd": xau_h4,
        "eurusd": eur_h4, "gbpusd": gbp_h4, "usdjpy": jpy_h4, "eurjpy": eurjpy_h4,
    }
    scores = {
        key: (_numeric_value(feed.get("score")) if feed.get("available") else None)
        for key, feed in feeds.items()
    }
    required = (dxy_h4, xau_h4, eur_h4, gbp_h4, jpy_h4, eurjpy_h4)
    available = sum(1 for feed in required if feed.get("available") and _numeric_value(feed.get("score")) is not None)
    quality = "FULL" if available == len(required) else ("PARTIAL" if available else "NONE")
    return scores, feeds, quality


def build_v13(config: dict[str, Any], report: dict[str, Any], src: dict[str, Any], now: datetime) -> dict[str, Any]:
    from concurrent.futures import ThreadPoolExecutor
    half_life = float(config.get("surprise_half_life_hours", 48))
    lookback = int(config.get("surprise_lookback_days", 7))
    scoring_on = bool(config.get("surprise_scoring_enabled", True))
    countries = str(config.get("eu_calendar_countries", "EU,DE,FR,IT,ES"))
    gb_countries = str(config.get("gb_calendar_countries", "GB"))
    jp_countries = str(config.get("jp_calendar_countries", "JP"))
    fx_symbols = list(config.get("eurusd_symbols") or ["EURUSD"])
    xauusd_symbols = list(config.get("xauusd_symbols") or ["XAUUSD"])
    gbpusd_symbols = list(config.get("gbpusd_symbols") or ["GBPUSD"])
    usdjpy_symbols = list(config.get("usdjpy_symbols") or ["USDJPY"])
    eurjpy_symbols = list(config.get("eurjpy_symbols") or ["EURJPY"])
    market_quotes = src.get("market_quotes", {}) or {}
    dxy_state = (market_quotes.get("dxy") or {}).get("market_state", "unknown")

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_ecb = pool.submit(fetch_ecb_yields)
        f_cal = pool.submit(fetch_eu_calendar, now, countries)
        f_gb_cal = pool.submit(fetch_eu_calendar, now, gb_countries)
        f_jp_cal = pool.submit(fetch_eu_calendar, now, jp_countries)
        f_fx = pool.submit(_fetch_one_biquote_asset, "eurusd", "EUR/USD", fx_symbols, now)
        f_gbp_fx = pool.submit(_fetch_one_biquote_asset, "gbpusd", "GBP/USD", gbpusd_symbols, now)
        f_jpy_fx = pool.submit(_fetch_one_biquote_asset, "usdjpy", "USD/JPY", usdjpy_symbols, now)
        f_eurjpy_fx = pool.submit(_fetch_one_biquote_asset, "eurjpy", "EUR/JPY", eurjpy_symbols, now)
        ecb_rows, ecb_ok, ecb_err = f_ecb.result()
        eu_rows, eu_cal_ok, eu_cal_err = f_cal.result()
        gb_rows, gb_cal_ok, gb_cal_err = f_gb_cal.result()
        jp_rows, jp_cal_ok, jp_cal_err = f_jp_cal.result()
        _, fx_quote, fx_errors = f_fx.result()
        _, gbp_quote, gbp_fx_errors = f_gbp_fx.result()
        _, jpy_quote, jpy_fx_errors = f_jpy_fx.result()
        _, eurjpy_quote, eurjpy_fx_errors = f_eurjpy_fx.result()

    eur_state = str(fx_quote.get("market_state") or "unknown")
    gbp_state = str(gbp_quote.get("market_state") or "unknown")
    jpy_state = str(jpy_quote.get("market_state") or "unknown")
    eurjpy_state = str(eurjpy_quote.get("market_state") or eur_state or jpy_state or "unknown")
    if str(dxy_state).upper() == "UNKNOWN":
        for candidate_state in (eur_state, gbp_state, jpy_state):
            if candidate_state.upper() in ("OPEN", "CLOSED"):
                dxy_state = candidate_state
                break
    xau_state = str((market_quotes.get("gold") or {}).get("market_state") or "unknown")
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_dxy_h4 = pool.submit(_fetch_one_fonda_h4, "dxy", ["DXY", "USDX"], now, dxy_state)
        f_xau_h4 = pool.submit(_fetch_one_fonda_h4, "xauusd", xauusd_symbols, now, xau_state)
        f_eur_h4 = pool.submit(_fetch_one_fonda_h4, "eurusd", fx_symbols, now, eur_state)
        f_gbp_h4 = pool.submit(_fetch_one_fonda_h4, "gbpusd", gbpusd_symbols, now, gbp_state)
        f_jpy_h4 = pool.submit(_fetch_one_fonda_h4, "usdjpy", usdjpy_symbols, now, jpy_state)
        f_eurjpy_h4 = pool.submit(_fetch_one_fonda_h4, "eurjpy", eurjpy_symbols, now, eurjpy_state)
        _, dxy_h4, dxy_h4_errors = f_dxy_h4.result()
        _, xau_h4, xau_h4_errors = f_xau_h4.result()
        _, eur_h4, eur_h4_errors = f_eur_h4.result()
        _, gbp_h4, gbp_h4_errors = f_gbp_h4.result()
        _, jpy_h4, jpy_h4_errors = f_jpy_h4.result()
        _, eurjpy_h4, eurjpy_h4_errors = f_eurjpy_h4.result()

    errors: list[str] = []
    for e in (ecb_err, eu_cal_err, gb_cal_err, jp_cal_err):
        if e:
            errors.append(e)
    errors.extend(f"EURUSD: {e}" for e in fx_errors[-2:])
    errors.extend(f"GBPUSD: {e}" for e in gbp_fx_errors[-2:])
    errors.extend(f"USDJPY: {e}" for e in jpy_fx_errors[-2:])
    errors.extend(f"EURJPY: {e}" for e in eurjpy_fx_errors[-2:])
    errors.extend(dxy_h4_errors[-2:])
    errors.extend(xau_h4_errors[-2:])
    errors.extend(eur_h4_errors[-2:])
    errors.extend(gbp_h4_errors[-2:])
    errors.extend(jpy_h4_errors[-2:])
    errors.extend(eurjpy_h4_errors[-2:])

    us_rows = src.get("economic_calendar", []) or []
    us_cal_ok = bool(src.get("sources", {}).get("calendar_biquote_actual_forecast", {}).get("ok"))
    nominal_rows = src.get("rates_rows", []) or []

    us_sums, us_used = _surprise_sums(us_rows, now, half_life, lookback) if us_cal_ok else ({}, {})
    eu_sums, eu_used = _surprise_sums(eu_rows, now, half_life, lookback) if eu_cal_ok else ({}, {})
    gb_sums, gb_used = _surprise_sums(gb_rows, now, half_life, lookback) if gb_cal_ok else ({}, {})
    jp_sums, jp_used = _surprise_sums(jp_rows, now, half_life, lookback) if jp_cal_ok else ({}, {})

    metrics = report.get("driver_metrics", {}) or {}
    rates = metrics.get("rates", {}) or {}
    dollar = metrics.get("dollar", {}) or {}
    real_bps = rates.get("real_10y_change_5_observations_bps") if rates.get("available") else None
    usd_pct = dollar.get("change_5_observations_pct") if dollar.get("available") else None

    # --- USD : rendements 2Y/10Y (Trésor US, 5 observations) ---
    c2 = change_over_observations([{"date": r["date"], "value": r["two_year"]} for r in nominal_rows if r.get("two_year") is not None], 5)
    c10 = change_over_observations([{"date": r["date"], "value": r["ten_year"]} for r in nominal_rows if r.get("ten_year") is not None], 5)
    parts = [(w, c["absolute_change"] * 100.0) for w, c in ((0.6, c2), (0.4, c10)) if c]
    yield_bps = (
        (sum(w * v for w, v in parts) / sum(w for w, _ in parts))
        if parts and rates.get("available") else None
    )

    # --- EUR : écart de taux 2 ans US - zone euro (dates communes) ---
    us2 = {r["date"]: r["two_year"] for r in nominal_rows if r.get("two_year") is not None}
    eu2 = {r["date"]: r["two_year"] for r in ecb_rows if r.get("two_year") is not None}
    spread_series = [{"date": d, "value": us2[d] - eu2[d]} for d in sorted(set(us2) & set(eu2))]
    spread_change = change_over_observations(spread_series, 5)
    ecb_latest_date = parse_date(ecb_rows[-1].get("date")) if ecb_rows else None
    ecb_age_days = (now.date() - ecb_latest_date).days if ecb_latest_date else None
    ecb_fresh = ecb_age_days is not None and 0 <= ecb_age_days <= max(5, int(config.get("rate_max_age_calendar_days", 5)))
    spread_bps = (
        spread_change["absolute_change"] * 100.0
        if spread_change and rates.get("available") and ecb_fresh else None
    )

    def surprise_pillar(ok: bool, total: float | None) -> int | None:
        if not (ok and scoring_on) or total is None:
            return None
        return _pillar_from_surprise(total)

    gold_real = _v13_bucket(real_bps, 15.0, 6.0)
    gold_usd = _v13_bucket(usd_pct, 0.5, 0.15)
    spread_b = _v13_bucket(spread_bps, 12.0, 5.0)
    technical_scores, technical_details, technical_quality = _build_fonda_technical_mapping(
        dxy_h4, xau_h4, eur_h4, gbp_h4, jpy_h4, eurjpy_h4,
    )

    auto: dict[str, dict[str, int | None]] = {
        "usd": {
            "inflation": surprise_pillar(us_cal_ok, _grouped_surprise_sum(us_sums, us_used, ("inflation",))),
            "labor": surprise_pillar(us_cal_ok, _grouped_surprise_sum(us_sums, us_used, ("labor", "growth"))),
            "yields": _v13_bucket(yield_bps, 15.0, 6.0),
        },
        "eur": {
            "hicp": surprise_pillar(eu_cal_ok, _grouped_surprise_sum(eu_sums, eu_used, ("inflation",))),
            "growth": surprise_pillar(eu_cal_ok, _grouped_surprise_sum(eu_sums, eu_used, ("labor", "growth"))),
            "spread": None if spread_b is None else -spread_b,   # écart qui se resserre = euro soutenu
        },
        "gold": {
            "real": None if gold_real is None else -gold_real,   # taux réels en hausse = or pénalisé
            "usd": None if gold_usd is None else -gold_usd,      # dollar en hausse = or pénalisé
        },
        "gbp": {
            "inflation": surprise_pillar(gb_cal_ok, _grouped_surprise_sum(gb_sums, gb_used, ("inflation",))),
            "labor": surprise_pillar(gb_cal_ok, _grouped_surprise_sum(gb_sums, gb_used, ("labor",))),
            "growth": surprise_pillar(gb_cal_ok, _grouped_surprise_sum(gb_sums, gb_used, ("growth",))),
        },
        "jpy": {
            "inflation": surprise_pillar(jp_cal_ok, _grouped_surprise_sum(jp_sums, jp_used, ("inflation",))),
            "labor": surprise_pillar(jp_cal_ok, _grouped_surprise_sum(jp_sums, jp_used, ("labor",))),
            "growth": surprise_pillar(jp_cal_ok, _grouped_surprise_sum(jp_sums, jp_used, ("growth",))),
        },
    }

    def basis(value: float | None, unit: str) -> str:
        return "indisponible" if value is None else f"{value:+.2f} {unit}"
    details = {
        "usd": {
            "inflation": {"basis": "surprises CPI/PPI/PCE US (pondérées, décroissance %.0f h)" % half_life, "events": us_used.get("inflation", [])[:4]},
            "labor": {"basis": "surprises emploi + activité US", "events": (us_used.get("labor", []) + us_used.get("growth", []))[:6]},
            "yields": {"basis": "variation 5 obs. rendements US 2Y/10Y (60/40) : " + basis(yield_bps, "pb")},
        },
        "eur": {
            "hicp": {"basis": "surprises inflation zone euro", "events": eu_used.get("inflation", [])[:4]},
            "growth": {"basis": "surprises croissance/emploi zone euro", "events": (eu_used.get("labor", []) + eu_used.get("growth", []))[:6]},
            "spread": {"basis": "variation 5 obs. écart US 2Y - EUR 2Y : " + basis(spread_bps, "pb"),
                       "spread_latest_pp": round(spread_series[-1]["value"], 3) if spread_series else None},
        },
        "gold": {
            "real": {"basis": "variation 5 obs. taux réel US 10Y : " + basis(real_bps, "pb")},
            "usd": {"basis": "variation dollar (source de scoring v1.2.5) : " + basis(usd_pct, "%")},
        },
        "gbp": {
            "inflation": {"basis": "surprises CPI/RPI britanniques réelles vs consensus", "events": gb_used.get("inflation", [])[:4]},
            "labor": {"basis": "surprises emploi/salaires britanniques réelles vs consensus", "events": gb_used.get("labor", [])[:4]},
            "growth": {"basis": "surprises PIB/PMI/activité britanniques réelles vs consensus", "events": gb_used.get("growth", [])[:4]},
            "policy": {"basis": "jugement manuel : communication et trajectoire BoE"},
            "spread": {"basis": "jugement manuel : différentiel de taux UK-US"},
            "risk": {"basis": "jugement manuel : risque politique / flux de refuge"},
        },
        "jpy": {
            "inflation": {"basis": "surprises CPI japonaises réelles vs consensus", "events": jp_used.get("inflation", [])[:4]},
            "labor": {"basis": "surprises emploi/salaires japonaises réelles vs consensus", "events": jp_used.get("labor", [])[:4]},
            "growth": {"basis": "surprises PIB/PMI/activité japonaises réelles vs consensus", "events": jp_used.get("growth", [])[:4]},
            "policy": {"basis": "jugement manuel : communication et trajectoire BoJ"},
            "spread": {"basis": "jugement manuel : différentiel de taux US-Japon"},
            "risk": {"basis": "jugement manuel : demande de yen refuge / carry trade"},
        },
    }

    partial: dict[str, float] = {}
    coverage: dict[str, int] = {}
    for asset, keys in V13_AUTO_PILLARS.items():
        total, covered = 0.0, 0
        for k in keys:
            v = auto[asset].get(k)
            if v is None:
                continue
            w = V13_PILLAR_WEIGHTS[asset][k]
            total += w * v / 2.0
            covered += w
        partial[asset] = round(total, 2)
        coverage[asset] = covered
    partial["xauusd"] = partial["gold"]
    partial["eurusd"] = round((partial["eur"] - partial["usd"]) / 2.0, 2)
    partial["gbpusd"] = round((partial["gbp"] - partial["usd"]) / 2.0, 2)
    partial["usdjpy"] = round((partial["usd"] - partial["jpy"]) / 2.0, 2)

    # Keep headline quality comparable with the previous version; each new pair
    # will receive its own coverage/quality from the currency fusion.
    core_assets = ("usd", "eur", "gold")
    n_total = sum(len(auto[a]) for a in core_assets)
    n_avail = sum(1 for a in core_assets for v in auto[a].values() if v is not None)
    quality = "FULL" if n_avail == n_total else ("PARTIAL" if n_avail >= 5 else ("MINIMAL" if n_avail >= 1 else "NONE"))

    # --- Calendrier à publier (US officiel+consensus, zone euro) ---
    cal: dict[tuple[str, str, str], dict[str, Any]] = {}
    us_display = _canonical_calendar_display_rows(src.get("events", []) or [], us_rows, now - timedelta(hours=12), now + timedelta(days=14), limit=250)
    for row in us_display:
        out = _v13_calendar_row(row, "US")
        if out:
            cal[(out["event_time"], out["country"], out["title"])] = out
    lo, hi = now - timedelta(hours=12), now + timedelta(days=14)
    for rows, label in ((eu_rows, "EU"), (gb_rows, "GB"), (jp_rows, "JP")):
        for row in rows:
            dt = _parse_datetime(row.get("time"))
            if dt and lo <= dt <= hi:
                out = _v13_calendar_row(row, label)
                if out:
                    cal[(out["event_time"], out["country"], out["title"])] = out
    calendar_rows = sorted(cal.values(), key=lambda r: (r["event_time"], r["country"], r["title"]))

    return {
        "ok": True, "engine_version": VERSION, "generated_at_utc": now.isoformat(), "quality": quality,
        "auto_pillars": auto, "details": details, "partial_scores": partial, "coverage_weight_pct": coverage,
        "fonda_technical": {"scores": technical_scores, "details": technical_details,
                            "engine": "BOT FONDA H4 / EMA20-EMA50 / ATR14",
                            "quality": technical_quality},
        "sources": {
            "ecb_yields": ecb_ok, "eu_calendar": eu_cal_ok, "us_calendar_consensus": us_cal_ok,
            "gb_calendar": gb_cal_ok, "jp_calendar": jp_cal_ok,
            "eurusd_quote": bool(fx_quote.get("available")),
            "gbpusd_quote": bool(gbp_quote.get("available")),
            "usdjpy_quote": bool(jpy_quote.get("available")),
            "eu_calendar_rows": len(eu_rows), "gb_calendar_rows": len(gb_rows),
            "jp_calendar_rows": len(jp_rows), "ecb_rows": len(ecb_rows),
        },
        "eurusd_quote": {k: fx_quote.get(k) for k in ("price", "change_1d_pct", "change_5d_pct", "as_of", "market_state", "available")},
        "gbpusd_quote": {k: gbp_quote.get(k) for k in ("price", "change_1d_pct", "change_5d_pct", "as_of", "market_state", "available")},
        "usdjpy_quote": {k: jpy_quote.get(k) for k in ("price", "change_1d_pct", "change_5d_pct", "as_of", "market_state", "available")},
        "calendar_rows": calendar_rows, "errors": errors,
    }


def compute_report_v13(config: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """compute_report() v1.2.5 inchangé + bloc v1.3 dans report['_v13'] (jamais envoyé au bridge)."""
    now = now or utc_now()
    report = compute_report(config, now)
    try:
        report["_v13"] = build_v13(config, report, _LAST_SRC.get("src") or {}, now)
    except Exception as exc:  # le moteur v1.2.5 ne doit jamais tomber à cause de la v1.3
        report["_v13"] = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}", "calendar_rows": []}
    return report


def _supabase_upsert(url: str, key: str, table: str, rows: list[dict[str, Any]], on_conflict: str,
                     resolution: str = "merge-duplicates") -> int:
    if not rows:
        return 0
    endpoint = f"{url}/rest/v1/{table}?on_conflict={urllib.parse.quote(on_conflict, safe=',')}"
    headers = {"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json",
               "Prefer": f"resolution={resolution},return=minimal", "User-Agent": USER_AGENT}
    for i in range(0, len(rows), 200):
        chunk = rows[i:i + 200]
        req = urllib.request.Request(endpoint, data=json.dumps(chunk, ensure_ascii=False).encode("utf-8"), method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                if response.status not in (200, 201, 204):
                    raise SourceError(f"Supabase {table} : HTTP {response.status}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise SourceError(f"Supabase {table} : HTTP {exc.code} {detail}") from exc
        except SourceError:
            raise
        except Exception as exc:
            raise SourceError(f"Supabase {table} : {exc.__class__.__name__}: {exc}") from exc
    return len(rows)


def _supabase_get(url: str, key: str, path_query: str) -> list[dict[str, Any]]:
    req = urllib.request.Request(f"{url}/rest/v1/{path_query}", method="GET",
                                 headers={"apikey": key, "Authorization": "Bearer " + key, "Accept": "application/json",
                                          "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data if isinstance(data, list) else []
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SourceError(f"Supabase GET {path_query.split('?')[0]} : HTTP {exc.code} {detail}") from exc
    except Exception as exc:
        raise SourceError(f"Supabase GET {path_query.split('?')[0]} : {exc.__class__.__name__}: {exc}") from exc




# ======================================================================================
# FONDA UNIFIE — fusion des piliers macro (app + moteur) et du score technique H4 partagé.
# Le résultat final est publié UNE fois par utilisateur, jamais recalculé par broker MT5.
# ======================================================================================
MANUAL_PILLAR_WEIGHTS = {
    "usd": {"fed": 30, "risk": 10},
    "eur": {"ecb": 30, "risk": 10},
    "gold": {"haven": 20, "flows": 10, "cb": 10},
    "gbp": {"policy": 25, "spread": 15, "risk": 10},
    "jpy": {"policy": 25, "spread": 15, "risk": 10},
}
AUTO_COVERAGE_MIN_PCT = 50.0
FUSION_MACRO_WEIGHT = 0.60
FUSION_TECHNICAL_WEIGHT = 0.40
FUSION_SOURCE = "FONDA-IMARA-UNIFIED"


def _load_fonda_user_context(url: str, key: str, uid: str) -> dict[str, Any]:
    """Charge les derniers jugements manuels validés et les réglages globaux de gate."""
    quoted_uid = urllib.parse.quote(uid)
    manual_rows = _supabase_get(
        url, key,
        f"fonda_reports?select=pillars,manual_touched,notes,report_date,slot,slot_idx&user_id=eq.{quoted_uid}"
        "&manual_confirmed=eq.true&order=report_date.desc,slot_idx.desc&limit=1",
    )
    manual_row = manual_rows[0] if manual_rows else {}
    raw_manual = manual_row.get("pillars") if isinstance(manual_row.get("pillars"), dict) else {}
    settings_rows = _supabase_get(url, key, f"app_settings?select=data&user_id=eq.{quoted_uid}&limit=1")
    raw_settings = settings_rows[0].get("data") if settings_rows else {}
    settings = raw_settings if isinstance(raw_settings, dict) else {}
    try:
        threshold = float(settings.get("gate_threshold", 30))
    except (TypeError, ValueError):
        threshold = 30.0
    return {
        "manual_pillars": raw_manual,
        "manual_touched": manual_row.get("manual_touched") if isinstance(manual_row.get("manual_touched"), list) else [],
        "manual_confirmed": bool(manual_row),
        "manual_report_date": manual_row.get("report_date"),
        "manual_slot": manual_row.get("slot"),
        "manual_notes": str(manual_row.get("notes") or "")[:500],
        "gate_enabled": settings.get("gate_enabled", True) is not False,
        "gate_threshold": round(clamp(threshold, 10.0, 60.0), 2),
    }


def build_final_macro(v13: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Fusionne les piliers automatiques et manuels, sans assimiler une absence à un neutre."""
    manual_confirmed = bool(context.get("manual_confirmed"))
    manual = context.get("manual_pillars") if isinstance(context.get("manual_pillars"), dict) else {}
    auto = v13.get("auto_pillars") if isinstance(v13.get("auto_pillars"), dict) else {}
    touched_raw = context.get("manual_touched")
    allowed_manual = {
        f"{asset}.{pillar}"
        for asset, fields in MANUAL_PILLAR_WEIGHTS.items()
        for pillar in fields
    }
    if isinstance(touched_raw, list):
        manual_touched = {str(key) for key in touched_raw if str(key) in allowed_manual}
    else:
        # Legacy fallback: a zero was historically the untouched form default.
        manual_touched = {
            f"{asset}.{pillar}"
            for asset, fields in manual.items() if isinstance(fields, dict)
            for pillar, value in fields.items()
            if f"{asset}.{pillar}" in allowed_manual
            and isinstance(value, (int, float)) and float(value) != 0.0
        }
    pillars: dict[str, dict[str, int]] = {}
    coverage: dict[str, float] = {}
    score_numerators: dict[str, float] = {}
    known_weights: dict[str, int] = {}

    for asset, weights in V13_PILLAR_WEIGHTS.items():
        manual_asset = manual.get(asset) if isinstance(manual.get(asset), dict) else {}
        auto_asset = auto.get(asset) if isinstance(auto.get(asset), dict) else {}
        pillars[asset] = {}
        numerator = 0.0
        covered_weight = 0

        for pillar, weight in weights.items():
            manual_value = (
                manual_asset.get(pillar)
                if manual_confirmed
                and f"{asset}.{pillar}" in manual_touched
                and pillar in MANUAL_PILLAR_WEIGHTS.get(asset, {})
                else None
            )
            auto_value = auto_asset.get(pillar) if pillar in V13_AUTO_PILLARS[asset] else None

            # La donnée automatique a priorité; en son absence un jugement app confirmé couvre le pilier.
            known = False
            if isinstance(auto_value, (int, float)):
                value = int(round(auto_value))
                covered_weight += weight
                numerator += weight * value / 2.0
                known = True
            elif isinstance(manual_value, (int, float)):
                value = int(round(manual_value))
                covered_weight += weight
                numerator += weight * value / 2.0
                known = True

            # Les piliers inconnus sont omis du snapshot; ils ne deviennent pas des zéros/NEUTRES fictifs.
            if known:
                pillars[asset][pillar] = max(-2, min(2, value))

        score_numerators[asset] = numerator
        known_weights[asset] = covered_weight
        coverage[asset] = round(100.0 * covered_weight / sum(weights.values()), 1)

    def weighted_score(asset: str) -> float | None:
        covered = known_weights[asset]
        if covered <= 0:
            return None
        return round(score_numerators[asset] * 100.0 / covered, 2)

    raw_scores = {asset: weighted_score(asset) for asset in V13_PILLAR_WEIGHTS}
    valid = {asset: coverage[asset] >= AUTO_COVERAGE_MIN_PCT for asset in V13_PILLAR_WEIGHTS}
    scores: dict[str, float | None] = {
        "usd": raw_scores["usd"] if valid["usd"] else None,
        "eur": raw_scores["eur"] if valid["eur"] else None,
        "gold": raw_scores["gold"] if valid["gold"] else None,
        "gbp": raw_scores["gbp"] if valid["gbp"] else None,
        "jpy": raw_scores["jpy"] if valid["jpy"] else None,
        "xauusd": raw_scores["gold"] if valid["gold"] else None,
        "eurusd": round((raw_scores["eur"] - raw_scores["usd"]) / 2.0, 2)
                  if valid["eur"] and valid["usd"] else None,
        "gbpusd": round((raw_scores["gbp"] - raw_scores["usd"]) / 2.0, 2)
                  if valid["gbp"] and valid["usd"] else None,
        "usdjpy": round((raw_scores["usd"] - raw_scores["jpy"]) / 2.0, 2)
                  if valid["usd"] and valid["jpy"] else None,
        "eurjpy": round((raw_scores["eur"] - raw_scores["jpy"]) / 2.0, 2)
                  if valid["eur"] and valid["jpy"] else None,
    }
    coverage["xauusd"] = coverage["gold"]
    coverage["eurusd"] = min(coverage["eur"], coverage["usd"])
    coverage["gbpusd"] = min(coverage["gbp"], coverage["usd"])
    coverage["usdjpy"] = min(coverage["usd"], coverage["jpy"])
    coverage["eurjpy"] = min(coverage["eur"], coverage["jpy"])
    threshold = float(context.get("gate_threshold", 30.0))

    def bias(value: float | None) -> str:
        if value is None: return "UNAVAILABLE"
        if value >= threshold: return "BULL"
        if value <= -threshold: return "BEAR"
        return "NEUTRAL"

    biases = {name: bias(value) for name, value in scores.items()}
    # La qualité globale décrit la disponibilité du moteur, sans invalider les
    # devises/paires qui disposent individuellement d'une couverture suffisante.
    # Une devise insuffisamment couverte reste UNAVAILABLE dans scores/biases.
    legs = [coverage["usd"], coverage["eur"], coverage["gold"]]
    valid_legs = sum(value >= AUTO_COVERAGE_MIN_PCT for value in legs)
    if all(value >= 99.9 for value in legs): quality = "FULL"
    elif valid_legs == len(legs): quality = "PARTIAL"
    elif valid_legs > 0: quality = "PARTIAL"
    elif any(value > 0 for value in legs): quality = "MINIMAL"
    else: quality = "NONE"
    return {
        "pillars": pillars, "scores": scores, "biases": biases,
        "coverage_pct": coverage, "quality": quality,
        "manual_confirmed": manual_confirmed,
    }


def build_fusion_record(
    uid: str, symbol: str, macro_score_100: float | None, macro_coverage_pct: float,
    technical_score: float | None, macro_quality: str, threshold_100: float,
    technical_context: dict[str, Any] | None, now: datetime,
) -> dict[str, Any]:
    """Construit le score final partagé : 60 % macro + 40 % FONDA technique H4 historique."""
    macro_score = (
        round(clamp(float(macro_score_100) / 100.0, -1.0, 1.0), 4)
        if macro_score_100 is not None and macro_coverage_pct >= AUTO_COVERAGE_MIN_PCT else None
    )
    if macro_score is not None and technical_score is not None:
        final_score = FUSION_MACRO_WEIGHT * macro_score + FUSION_TECHNICAL_WEIGHT * technical_score
        fusion_quality = "FULL"
    elif macro_score is not None:
        final_score = macro_score; fusion_quality = "PARTIAL"
    elif technical_score is not None:
        final_score = technical_score; fusion_quality = "PARTIAL"
    else:
        final_score = None; fusion_quality = "NONE"
    final_score = round(clamp(final_score, -1.0, 1.0), 4) if final_score is not None else None
    threshold = clamp(float(threshold_100) / 100.0, 0.10, 0.60)
    if final_score is None: final_bias = "UNAVAILABLE"
    elif final_score >= threshold: final_bias = "BULL"
    elif final_score <= -threshold: final_bias = "BEAR"
    else: final_bias = "NEUTRAL"
    technical_context = technical_context if isinstance(technical_context, dict) else {}
    return {
        "user_id": uid, "account_id": None, "source_bot": FUSION_SOURCE, "symbol": symbol,
        "macro_score": macro_score, "technical_score": technical_score, "final_score": final_score,
        "bias": final_bias, "macro_quality": macro_quality, "fusion_quality": fusion_quality,
        "macro_coverage_pct": round(float(macro_coverage_pct), 1),
        "components": {
            "fusion": {"macro_weight": FUSION_MACRO_WEIGHT, "technical_weight": FUSION_TECHNICAL_WEIGHT,
                       "policy": "si une composante manque, la composante disponible est utilisée seule"},
            "macro": {"score": macro_score, "coverage_pct": round(float(macro_coverage_pct), 1),
                      "quality": macro_quality, "engine": VERSION},
            "technical": {"score": technical_score, "provider": technical_context.get("provider"),
                          "symbol": technical_context.get("symbol"),
                          "history_as_of": technical_context.get("history_as_of"),
                          "age_hours": technical_context.get("age_hours"),
                          "market_state": technical_context.get("market_state"),
                          "method": "formule H4 du bot : 50% (Close-EMA50)/(2*ATR14) + 50% (EMA20-EMA50)/ATR14"},
            "gate_threshold": round(float(threshold_100), 2),
        },
        "engine_version": "FONDA-IMARA-1.3.0-UNIFIED-60-40",
        "created_at": now.isoformat(),
    }


def publish_v13(report: dict[str, Any], config: dict[str, Any], with_auto: bool = True, now: datetime | None = None) -> dict[str, Any]:
    """Publie le calendrier, le FONDA macro fusionné et le score final commun à tous les comptes."""
    url = str(config.get("supabase_url", "")).strip().rstrip("/")
    key = str(config.get("supabase_service_key", "")).strip()
    uid = str(config.get("supabase_user_id", "")).strip()
    v13 = report.get("_v13") or {}
    if not url or not key or not uid:
        return {"skipped": "supabase_url / service_key / user_id manquants dans la configuration FONDA"}
    if not v13.get("ok"):
        return {"skipped": "bloc v1.3 indisponible : " + str(v13.get("error", "inconnu"))}

    now = now or utc_now()
    result: dict[str, Any] = {}
    try:
        context = _load_fonda_user_context(url, key, uid)
        final_macro = build_final_macro(v13, context)
        slot, slot_idx, local_day = _v13_slot(config, now)

        try:
            result["calendar_events"] = _supabase_upsert(
                url, key, "calendar_events", v13.get("calendar_rows", []),
                "event_time,country,title",
            )
        except SourceError as exc:
            result["calendar_error"] = str(exc)

        auto_row = {
            "user_id": uid, "report_date": local_day, "slot": slot, "slot_idx": slot_idx,
            "quality": v13.get("quality"),
            "auto_pillars": {
                asset: {pillar: value for pillar, value in pillars.items() if value is not None}
                for asset, pillars in (v13.get("auto_pillars") or {}).items()
            },
            "details": v13.get("details", {}), "partial_scores": v13.get("partial_scores", {}),
            "engine_version": VERSION, "generated_at": now.isoformat(),
            "final_pillars": final_macro["pillars"], "final_scores": final_macro["scores"],
            "final_biases": final_macro["biases"], "final_coverage_pct": final_macro["coverage_pct"],
            "final_quality": final_macro["quality"], "manual_confirmed": final_macro["manual_confirmed"],
            "gate_threshold": context["gate_threshold"], "gate_enabled": context["gate_enabled"],
            "source_health": {
                "sources": v13.get("sources", {}), "errors": v13.get("errors", [])[:20],
                "manual_report_date": context.get("manual_report_date"),
                "manual_confirmed": context.get("manual_confirmed"),
            },
        }
        try:
            result["fonda_auto"] = _supabase_upsert(
                url, key, "fonda_auto", [auto_row], "user_id,report_date,slot",
            )
            result["slot"] = f"{local_day} {slot}"
            result["final_macro_quality"] = final_macro["quality"]
            result["final_macro_scores"] = final_macro["scores"]
        except SourceError as exc:
            result["auto_error"] = str(exc)
            return result

        if with_auto:
            technical = v13.get("fonda_technical") if isinstance(v13.get("fonda_technical"), dict) else {}
            technical_scores = technical.get("scores") if isinstance(technical.get("scores"), dict) else {}
            technical_details = technical.get("details") if isinstance(technical.get("details"), dict) else {}

            def macro_quality_for(coverage: float) -> str:
                if coverage >= 99.9: return "FULL"
                if coverage >= AUTO_COVERAGE_MIN_PCT: return "PARTIAL"
                return "NONE"

            fusion_rows = [
                build_fusion_record(
                    uid, "XAUUSD", final_macro["scores"].get("xauusd"),
                    final_macro["coverage_pct"].get("xauusd", 0.0),
                    technical_scores.get("xauusd"),
                    macro_quality_for(final_macro["coverage_pct"].get("xauusd", 0.0)),
                    context["gate_threshold"], technical_details.get("xauusd"), now,
                ),
                build_fusion_record(
                    uid, "EURUSD", final_macro["scores"].get("eurusd"),
                    final_macro["coverage_pct"].get("eurusd", 0.0),
                    technical_scores.get("eurusd"),
                    macro_quality_for(final_macro["coverage_pct"].get("eurusd", 0.0)),
                    context["gate_threshold"], technical_details.get("eurusd"), now,
                ),
                build_fusion_record(
                    uid, "GBPUSD", final_macro["scores"].get("gbpusd"),
                    final_macro["coverage_pct"].get("gbpusd", 0.0),
                    technical_scores.get("gbpusd"),
                    macro_quality_for(final_macro["coverage_pct"].get("gbpusd", 0.0)),
                    context["gate_threshold"], technical_details.get("gbpusd"), now,
                ),
                build_fusion_record(
                    uid, "USDJPY", final_macro["scores"].get("usdjpy"),
                    final_macro["coverage_pct"].get("usdjpy", 0.0),
                    technical_scores.get("usdjpy"),
                    macro_quality_for(final_macro["coverage_pct"].get("usdjpy", 0.0)),
                    context["gate_threshold"], technical_details.get("usdjpy"), now,
                ),
                build_fusion_record(
                    uid, "EURJPY", final_macro["scores"].get("eurjpy"),
                    final_macro["coverage_pct"].get("eurjpy", 0.0),
                    technical_scores.get("eurjpy"),
                    macro_quality_for(final_macro["coverage_pct"].get("eurjpy", 0.0)),
                    context["gate_threshold"], technical_details.get("eurjpy"), now,
                ),
            ]
            try:
                result["fonda_scores"] = _supabase_upsert(
                    url, key, "fonda_scores", fusion_rows, "user_id,source_bot,symbol",
                )
            except SourceError as exc:
                result["fusion_error"] = str(exc)
            # Keep fonda_reports exclusively for human-confirmed app recaps.
            # The automatic + merged snapshot is already persisted in fonda_auto.
    except SourceError as exc:
        result["publish_error"] = str(exc)
    return result


PUBLICATION_ERROR_KEYS = (
    "skipped", "publish_error", "calendar_error", "auto_error",
    "auto_skipped", "recap_error", "fusion_error",
)


def _publication_errors(result: dict[str, Any]) -> list[str]:
    """Return publication failures, including the final macro/technical fusion write."""
    if not isinstance(result, dict):
        return ["Réponse de publication invalide"]
    return [f"{key}: {result[key]}" for key in PUBLICATION_ERROR_KEYS if result.get(key)]


def describe_v13(report: dict[str, Any]) -> None:
    v13 = report.get("_v13") or {}
    print("\n=== FONDA v1.3 — EUR / USD / GOLD (piliers automatiques) ===")
    if not v13.get("ok"):
        print("Bloc v1.3 indisponible :", v13.get("error", "inconnu"))
        return
    print("Qualité piliers auto :", v13["quality"], "| couverture du poids :", v13["coverage_weight_pct"], "(le reste = jugement manuel dans l'app)")
    for asset, pillars in v13["auto_pillars"].items():
        line = ", ".join(f"{k}={'n/d' if v is None else format(v, '+d')}" for k, v in pillars.items())
        print(f"{asset.upper():5s} : {line}")
    ps = v13["partial_scores"]
    print(f"Scores partiels (auto seulement) : USD {ps['usd']:+.0f} | EUR {ps['eur']:+.0f} | GOLD {ps['gold']:+.0f} | EURUSD {ps['eurusd']:+.0f}")
    technical = v13.get("fonda_technical") or {}
    technical_scores = technical.get("scores") or {}
    technical_details = technical.get("details") or {}
    print("FONDA technique H4 commun : qualité %s" % technical.get("quality", "NONE"))
    for symbol in ("xauusd", "eurusd", "usd"):
        detail = technical_details.get(symbol) or {}
        print("  %s : score %s | symbole %s | clôture H4 %s | âge %s h" % (
            symbol.upper(), technical_scores.get(symbol), detail.get("symbol"),
            detail.get("history_as_of"), detail.get("age_hours")))
    src_status = v13["sources"]
    print("Sources :", ", ".join(f"{k}={'OK' if v is True else ('ABSENT' if v is False else v)}" for k, v in src_status.items()))
    q = v13.get("eurusd_quote") or {}
    if q.get("available"):
        print(f"EURUSD : {q.get('price')} (5 j : {q.get('change_5d_pct')} %)")
    print(f"Calendrier à publier : {len(v13['calendar_rows'])} événements (US + zone euro)")
    for e in v13.get("errors", [])[:6]:
        print(" -", e)


def run_schedule(config: dict[str, Any], interval: int) -> int:
    """Collecte périodique; n'envoie qu'aux heures configurées, heure locale Lisbonne."""
    tz_name = str(config.get("display_timezone", "Europe/Lisbon"))
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        print(f"Fuseau horaire invalide ({tz_name}): {exc}")
        return 2

    raw_times = config.get("scheduled_report_times", ["07:45", "14:00", "20:00"])
    report_times = set()
    for value in raw_times:
        try:
            report_times.add(datetime.strptime(str(value), "%H:%M").strftime("%H:%M"))
        except ValueError:
            print(f"Horaire ignoré car invalide : {value!r}")
    if not report_times:
        print("Aucun horaire valide dans scheduled_report_times.")
        return 2

    # In schedule mode, enforce a maximum five-minute interval regardless of older config.
    interval = min(max(300, int(interval)), 300)
    sent_slots: set[str] = set()
    last_poll = 0.0
    print(f"FONDA IMARA — planification active ({tz_name})")
    print("Rapports : " + ", ".join(sorted(report_times)))
    print(f"Surveillance : toutes les {interval} secondes. Ctrl+C pour arrêter.")
    while True:
        try:
            now_local = datetime.now(tz)
            minute_key = now_local.strftime("%Y-%m-%d %H:%M")
            is_report_slot = now_local.strftime("%H:%M") in report_times and minute_key not in sent_slots

            if is_report_slot:
                # Mark before work so slow source requests cannot trigger duplicate sends in this minute.
                sent_slots.add(minute_key)
                report = compute_report_v13(config)
                describe_report(report)
                describe_v13(report)
                pub = publish_v13(report, config, with_auto=True)
                print("\\nSupabase :", json.dumps(pub, ensure_ascii=False))
                for error in _publication_errors(pub):
                    print("ERREUR PUBLICATION FONDA :", error)
                allowed, reason = report_send_allowed(report, config)
                if not allowed:
                    print(f"\nEnvoi planifié ignoré : {reason}.")
                else:
                    print("\nRéponse IMARA :", json.dumps(send_report(report), ensure_ascii=False))
                last_poll = time.monotonic()
            elif time.monotonic() - last_poll >= interval:
                report = compute_report_v13(config)
                describe_report(report)
                print("\nSurveillance : diagnostic uniquement, aucun envoi.")
                print("Supabase (calendrier) :", json.dumps(publish_v13(report, config, with_auto=False), ensure_ascii=False))
                last_poll = time.monotonic()

            # Small checks allow the scheduler to catch the configured minute reliably.
            time.sleep(10)
        except KeyboardInterrupt:
            print("\nPlanificateur FONDA arrêté.")
            return 0
        except Exception as exc:
            print(f"\nERREUR FONDA planifié: {exc.__class__.__name__}: {exc}")
            time.sleep(15)


def main() -> int:
    parser = argparse.ArgumentParser(description="Moteur macro Gold local FONDA IMARA")
    parser.add_argument("--send", action="store_true", help="envoyer le rapport au backend IMARA local")
    parser.add_argument("--watch", action="store_true", help="répéter jusqu'à interruption clavier")
    parser.add_argument("--schedule", action="store_true", help="surveiller périodiquement et envoyer aux horaires configurés")
    parser.add_argument("--supabase", action="store_true", help="v1.3 : publier calendrier et piliers auto vers Supabase (app mobile)")
    args = parser.parse_args()
    save_default_config()
    config = dict(load_json(CONFIG_PATH, DEFAULT_CONFIG) or DEFAULT_CONFIG)
    # Exécution GitHub Actions : les secrets viennent de l'environnement, jamais d'un fichier du dépôt.
    for env_name, cfg_key in (("SUPABASE_URL", "supabase_url"), ("SUPABASE_SERVICE_KEY", "supabase_service_key"),
                              ("SUPABASE_USER_ID", "supabase_user_id"), ("FRED_API_KEY", "fred_api_key")):
        env_value = os.environ.get(env_name, "").strip()
        if env_value:
            config[cfg_key] = env_value
    interval = max(300, int(config.get("poll_seconds", 900)))
    publish_failed = False
    if args.schedule:
        return run_schedule(config, interval)
    while True:
        try:
            report = compute_report_v13(config)
            describe_report(report)
            describe_v13(report)
            if args.supabase:
                pub = publish_v13(report, config, with_auto=True)
                print("\nSupabase :", json.dumps(pub, ensure_ascii=False))
                if _publication_errors(pub):
                    publish_failed = True
            if args.send:
                allowed, reason = report_send_allowed(report, config)
                if not allowed:
                    print(f"\nEnvoi ignoré : {reason}.")
                else:
                    print("\nRéponse IMARA :", json.dumps(send_report(report), ensure_ascii=False))
            else:
                print("\nMode diagnostic : aucun rapport envoyé. Ajoute --send seulement après vérification.")
        except KeyboardInterrupt:
            print("\nFONDA IMARA arrêté.")
            return 0
        except Exception as exc:
            print(f"\nERREUR FONDA: {exc.__class__.__name__}: {exc}")
            if not args.watch:
                return 1
        if not args.watch:
            return 1 if publish_failed else 0
        print(f"\nProchaine collecte dans {interval} secondes. Ctrl+C pour arrêter.")
        try:
            time.sleep(interval)
        except KeyboardInterrupt:
            print("\nFONDA IMARA arrêté.")
            return 0

if __name__ == "__main__":
    raise SystemExit(main())