import json
import math
import os
import time
from typing import Dict, List

import numpy as np
import pandas as pd
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from statsmodels.tsa.statespace.dynamic_factor import DynamicFactor
from statsmodels.tsa.statespace.structural import UnobservedComponents

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend")
CACHE_DIR = os.path.join(BASE_DIR, "cache")

WB_BASE = "https://api.worldbank.org/v2"
USER_AGENT = "resilience-dashboard/0.1"

TRAIN_START = 2010
TRAIN_END = 2023
VIEW_START = 2019
VIEW_END = 2030

YAHOO_SYMBOLS = [
    "INDA",  # iShares MSCI India ETF
    "EPI",   # WisdomTree India Earnings ETF
    "VWO",   # Vanguard FTSE Emerging Markets ETF
    "^NSEI", # Nifty 50
    "USDINR=X",
]

INDICATORS = {
    "economic": {
        "NY.GDP.MKTP.CD": "GDP (current US$)",
        "NY.GDP.PCAP.CD": "GDP per capita (current US$)",
        "FP.CPI.TOTL.ZG": "Inflation, consumer prices (annual %)",
        "NE.EXP.GNFS.ZS": "Exports of goods and services (% of GDP)",
    },
    "social": {
        "SP.DYN.LE00.IN": "Life expectancy at birth (years)",
        "SE.ADT.LITR.ZS": "Literacy rate, adult total (% of people ages 15+)",
        "SP.POP.TOTL": "Population, total",
        "SI.POV.GINI": "Gini index (World Bank estimate)",
    },
    "infrastructure": {
        "IT.NET.USER.ZS": "Internet users (% of population)",
        "EG.ELC.ACCS.ZS": "Access to electricity (% of population)",
        "IS.ROD.PAVED.ZS": "Roads paved (% of total roads)",
        "EG.USE.ELEC.KH.PC": "Electric power consumption (kWh per capita)",
    },
    "institutional": {
        "CC.EST": "Control of Corruption (estimate)",
        "GE.EST": "Government Effectiveness (estimate)",
        "RL.EST": "Rule of Law (estimate)",
        "VA.EST": "Voice and Accountability (estimate)",
    },
}

app = FastAPI()
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


@app.get("/api/countries")
def countries():
    url = f"{WB_BASE}/country?format=json&per_page=400"
    data = fetch_json(url, "countries", ttl=24 * 3600)
    if not isinstance(data, list) or len(data) < 2:
        raise HTTPException(status_code=502, detail="World Bank API unavailable")
    items = []
    for item in data[1]:
        if item.get("region", {}).get("id") == "NA":
            continue
        items.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "region": item.get("region", {}).get("value"),
        })
    items.sort(key=lambda x: x["name"])
    return {"countries": items}


@app.get("/api/series")
def series(country: str):
    country = country.strip().upper()
    indicators = gather_indicator_series(country)
    payload = build_payload(country, indicators)
    return payload


@app.get("/api/live/yahoo")
def live_yahoo():
    symbols = ",".join(YAHOO_SYMBOLS)
    url = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={symbols}"
    data = fetch_json(url, f"yahoo_{symbols}", ttl=300, headers={"User-Agent": USER_AGENT})
    results = data.get("quoteResponse", {}).get("result", []) if isinstance(data, dict) else []
    return {"symbols": results}


@app.get("/api/live/youtube")
def live_youtube(query: str = "economic resilience"):
    url = "https://www.youtube.com/feeds/videos.xml"
    params = {"search_query": query}
    text = fetch_text(url, params=params, cache_key=f"youtube_{query}", ttl=600)
    entries = parse_youtube_feed(text)
    return {"query": query, "entries": entries}


@app.get("/api/live/reddit")
def live_reddit(query: str = "economy"):
    url = "https://www.reddit.com/r/worldnews/search.json"
    params = {
        "q": query,
        "restrict_sr": "1",
        "sort": "new",
        "t": "day",
        "limit": "10",
    }
    headers = {"User-Agent": USER_AGENT}
    data = fetch_json(url, f"reddit_{query}", ttl=300, params=params, headers=headers)
    posts = []
    if isinstance(data, dict):
        for child in data.get("data", {}).get("children", []):
            info = child.get("data", {})
            posts.append({
                "title": info.get("title"),
                "url": f"https://reddit.com{info.get('permalink', '')}",
                "score": info.get("score"),
            })
    return {"query": query, "posts": posts}


@app.get("/api/live/gdelt")
def live_gdelt(query: str = "economic growth"):
    url = "https://api.gdeltproject.org/api/v2/doc/doc"
    params = {
        "query": query,
        "mode": "ArtList",
        "format": "json",
        "maxrecords": "10",
    }
    data = fetch_json(url, f"gdelt_{query}", ttl=600, params=params)
    articles = []
    if isinstance(data, dict):
        for item in data.get("articles", []):
            articles.append({
                "title": item.get("title"),
                "url": item.get("url"),
                "source": item.get("sourceCountry"),
            })
    return {"query": query, "articles": articles}


@app.get("/api/live/wikipedia")
def live_wikipedia(title: str = "Economy"):
    end = time.strftime("%Y%m%d", time.gmtime())
    start = time.strftime("%Y%m%d", time.gmtime(time.time() - 6 * 86400))
    url = (
        "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
        f"en.wikipedia/all-access/all-agents/{title}/daily/{start}/{end}"
    )
    data = fetch_json(url, f"wiki_{title}_{start}_{end}", ttl=600, headers={"User-Agent": USER_AGENT})
    items = data.get("items", []) if isinstance(data, dict) else []
    if not items:
        return {"title": title, "last_day": None, "avg_7d": None}
    last_day = items[-1].get("views")
    avg_7d = sum(item.get("views", 0) for item in items) / len(items)
    return {"title": title, "last_day": last_day, "avg_7d": round(avg_7d, 2)}


@app.get("/api/live/coingecko")
def live_coingecko():
    url = "https://api.coingecko.com/api/v3/global"
    data = fetch_json(url, "coingecko_global", ttl=300)
    market = data.get("data", {}) if isinstance(data, dict) else {}
    return {
        "market_cap_usd": market.get("total_market_cap", {}).get("usd"),
        "market_cap_change_24h": market.get("market_cap_change_percentage_24h_usd"),
        "btc_dominance": market.get("market_cap_percentage", {}).get("btc"),
    }


@app.get("/api/methodology")
def methodology():
    return {
        "window": f"{VIEW_START}-{VIEW_END}",
        "sources": [
            "World Bank Open Data (indicators + country list)",
            "Yahoo Finance (public quote API)",
            "YouTube public RSS feeds",
            "Reddit public JSON API",
            "GDELT 2.1 API",
            "Wikimedia Pageviews API",
            "CoinGecko public API",
        ],
        "models": [
            "BSTS via state-space structural time series (local linear trend)",
            "DFM via statsmodels DynamicFactor with 1 latent factor",
        ],
        "normalization": "z-score converted to percentile using normal CDF",
    }


def build_payload(country: str, indicators: Dict[str, Dict[str, List[Dict]]]):
    years = list(range(VIEW_START, VIEW_END + 1))
    train_years = list(range(TRAIN_START, TRAIN_END + 1))

    all_series = {}
    max_actual_year = None
    for category, indicator_map in indicators.items():
        for indicator_id, points in indicator_map.items():
            series = to_series(points)
            all_series[indicator_id] = series
            if not series.empty:
                year = int(series.dropna().index.max())
                if max_actual_year is None or year > max_actual_year:
                    max_actual_year = year

    dfm_forecasts = build_dfm_forecasts(all_series, train_years, VIEW_END - TRAIN_END)

    categories = {}
    category_index = {}
    last_actual_year = min(TRAIN_END, max_actual_year) if max_actual_year else TRAIN_END

    for category, indicator_map in indicators.items():
        categories[category] = {}
        for indicator_id, points in indicator_map.items():
            series = to_series(points)
            train = series.loc[train_years].dropna()
            bsts_forecast = bsts_forecast_series(train, VIEW_END - TRAIN_END)
            dfm_forecast = dfm_forecasts.get(indicator_id)
            forecast_values = combine_forecasts(bsts_forecast, dfm_forecast)

            combined = {}
            for year in train_years:
                val = series.get(year, np.nan)
                combined[year] = None if pd.isna(val) else float(val)
            for i, year in enumerate(range(TRAIN_END + 1, VIEW_END + 1)):
                combined[year] = None if np.isnan(forecast_values[i]) else float(forecast_values[i])

            values_for_norm = [v for v in combined.values() if v is not None]
            norm_values = normalize_series(combined, values_for_norm)

            categories[category][indicator_id] = {
                "name": INDICATORS[category].get(indicator_id, indicator_id),
                "series": {str(k): v for k, v in combined.items() if k in years},
                "normalized": {str(k): v for k, v in norm_values.items() if k in years},
            }

        category_index[category] = build_category_index(categories[category], years)

    return {
        "country": country,
        "years": years,
        "last_actual_year": last_actual_year,
        "categories": categories,
        "category_index": category_index,
    }


def build_category_index(category_data: Dict[str, Dict], years: List[int]):
    index = {}
    for year in years:
        values = []
        for indicator in category_data.values():
            value = indicator["normalized"].get(str(year))
            if value is not None:
                values.append(value)
        index[str(year)] = float(np.mean(values)) if values else None
    return index


def normalize_series(series: Dict[int, float], values: List[float]):
    if not values:
        return {k: None for k in series}
    mean = float(np.mean(values))
    std = float(np.std(values)) if np.std(values) > 0 else 1.0
    normalized = {}
    for year, value in series.items():
        if value is None:
            normalized[year] = None
            continue
        z = (value - mean) / std
        pct = 0.5 * (1.0 + math.erf(z / math.sqrt(2))) * 100.0
        normalized[year] = float(round(pct, 2))
    return normalized


def build_dfm_forecasts(series_map: Dict[str, pd.Series], train_years: List[int], steps: int):
    if steps <= 0:
        return {}
    df = pd.DataFrame({k: v for k, v in series_map.items()})
    df = df.reindex(train_years)
    df = df.astype(float)
    df = df.interpolate(limit_direction="both").ffill().bfill()
    if df.shape[0] < 6 or df.shape[1] < 2:
        return {}
    try:
        model = DynamicFactor(df, k_factors=1, factor_order=1)
        res = model.fit(disp=False)
        fcast = res.get_forecast(steps=steps).predicted_mean
        forecasts = {}
        for col in fcast.columns:
            forecasts[col] = fcast[col].to_numpy()
        return forecasts
    except Exception:
        return {}


def bsts_forecast_series(series: pd.Series, steps: int):
    if steps <= 0:
        return np.array([])
    if series.empty:
        return np.array([np.nan] * steps)
    if len(series) < 3:
        return np.array([series.iloc[-1]] * steps)
    try:
        model = UnobservedComponents(series, level="local linear trend")
        res = model.fit(disp=False)
        forecast = res.get_forecast(steps=steps).predicted_mean
        return forecast.to_numpy()
    except Exception:
        return np.array([series.iloc[-1]] * steps)


def combine_forecasts(bsts: np.ndarray, dfm: np.ndarray):
    if dfm is None:
        return bsts
    if bsts.shape != dfm.shape:
        return bsts
    combined = 0.5 * bsts + 0.5 * dfm
    return combined


def to_series(points: List[Dict]):
    data = {}
    for point in points:
        year = point.get("date")
        value = point.get("value")
        if year is None:
            continue
        year_int = int(year)
        data[year_int] = value
    series = pd.Series(data)
    return series.sort_index()


def gather_indicator_series(country: str):
    indicators = {}
    for category, indicator_map in INDICATORS.items():
        indicators[category] = {}
        for indicator_id in indicator_map:
            indicators[category][indicator_id] = fetch_indicator(country, indicator_id)
    return indicators


def fetch_indicator(country: str, indicator_id: str):
    url = f"{WB_BASE}/country/{country}/indicator/{indicator_id}?format=json&per_page=200"
    cache_key = f"{country}_{indicator_id}"
    data = fetch_json(url, cache_key, ttl=24 * 3600)
    if not isinstance(data, list) or len(data) < 2:
        return []
    return data[1]


def fetch_json(url: str, cache_key: str, ttl: int = 3600, params=None, headers=None):
    path = cache_path(cache_key)
    cached = load_cache(path, ttl)
    if cached is not None:
        return cached
    resp = requests.get(url, params=params, headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    save_cache(path, data)
    return data


def fetch_text(url: str, params=None, cache_key: str = "text", ttl: int = 600):
    path = cache_path(cache_key)
    cached = load_cache(path, ttl)
    if cached is not None:
        return cached
    resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=30)
    resp.raise_for_status()
    text = resp.text
    save_cache(path, text)
    return text


def cache_path(cache_key: str):
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in cache_key)
    return os.path.join(CACHE_DIR, f"{safe}.json")


def load_cache(path: str, ttl: int):
    if not os.path.exists(path):
        return None
    if time.time() - os.path.getmtime(path) > ttl:
        return None
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def save_cache(path: str, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def parse_youtube_feed(text: str):
    import xml.etree.ElementTree as ET

    entries = []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return entries

    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in root.findall("atom:entry", ns):
        title = entry.findtext("atom:title", default="", namespaces=ns)
        link = entry.find("atom:link", ns)
        href = link.attrib.get("href") if link is not None else ""
        published = entry.findtext("atom:published", default="", namespaces=ns)
        entries.append({"title": title, "url": href, "published": published})
    return entries


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
