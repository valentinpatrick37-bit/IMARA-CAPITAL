"""Verified macro data adapters. FRED observations are raw data, not directional scores."""
from datetime import date
import httpx
from .config import settings

FRED_SERIES = {
    "us_2y_yield":"DGS2",
    "us_10y_yield":"DGS10",
    "us_10y_real_yield":"DFII10",
    "us_cpi_index":"CPIAUCSL",
    "us_unemployment_rate":"UNRATE",
    "us_nonfarm_payrolls":"PAYEMS",
}

async def fetch_fred(series_id: str, observation_start: date | None = None) -> list[dict]:
    if not settings.fred_api_key:
        raise RuntimeError("FRED_API_KEY is not configured")
    if series_id not in FRED_SERIES.values():
        raise ValueError("Series not allowlisted")
    params = {"series_id":series_id, "api_key":settings.fred_api_key,
              "file_type":"json", "sort_order":"desc", "limit":20}
    if observation_start:
        params["observation_start"] = observation_start.isoformat()
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get("https://api.stlouisfed.org/fred/series/observations", params=params)
        response.raise_for_status()
        payload = response.json()
    return [{"date":x["date"], "value":None if x["value"]=="." else float(x["value"]),
             "series_id":series_id, "source":"FRED"} for x in payload.get("observations", [])]
