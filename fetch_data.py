import os
import re
import json
import yaml
import feedparser
import requests
import numpy as np
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone, timedelta

IST = timezone(timedelta(hours=5, minutes=30))

VALUATION_PROXIES = {
    "^NSEI": ["NIFTYBEES.NS"],
    "^BSESN": ["SENSEXADD.NS", "NIFTYBEES.NS"],
    "^NSMIDCP": ["JUNIORBEES.NS"],
    "^NSEMDCP150": ["MID150BEES.NS"],
    "^CRSLDX": ["MONIFTY500.NS"],
    "^NSEBANK": ["BANKBEES.NS"],
    "^CNXPSUBANK": ["PSUBNKBEES.NS"],
    "^CNXIT": ["ITBEES.NS"],
    "^CNXPHARMA": ["PHARMABEES.NS", "HEALTHY.NS", "AXISHCETF.NS"],
    "^CNXINFRA": ["INFRABEES.NS"],
    "^CNXAUTO": ["AUTOBEES.NS"],
    "^CNXFMCG": ["FMCGIETF.NS", "CONSUMBEES.NS", "AXISCONSUM.NS"],
    "^CNXMETAL": ["METALIETF.NS"],
    "^CNXENERGY": ["OILIETF.NS"],
    "^GSPC": ["SPY"],
    "^DJI": ["DIA"],
    "^NDX": ["QQQ"],
    "^FTSE": ["EWU"],
    "^FCHI": ["EWQ"],
    "^N225": ["EWJ"],
    "^GDAXI": ["EWG"],
    "^HSI": ["EWH"],
}

# Verified search queries for genuine Direct Plan - Growth Indian Debt & Liquid Funds
DEBT_FUND_QUERIES = [
    {"category": "Liquid", "query": "HDFC Liquid Fund"},
    {"category": "Liquid", "query": "ICICI Prudential Liquid Fund"},
    {"category": "Money Market", "query": "HDFC Money Market Fund"},
    {"category": "Low Duration", "query": "SBI Magnum Low Duration Fund"},
    {"category": "Short Duration", "query": "HDFC Short Term Debt Fund"},
    {"category": "Short Duration", "query": "ICICI Prudential Short Term Fund"},
    {"category": "Corporate Bond", "query": "Aditya Birla Sun Life Corporate Bond Fund"},
    {"category": "Banking & PSU", "query": "Axis Banking & PSU Debt Fund"},
    {"category": "Gilt / Long Dur.", "query": "SBI Magnum Gilt Fund"},
    {"category": "Gilt / Long Dur.", "query": "ICICI Prudential Gilt Fund"},
]


def load_config():
    with open("config.yaml", "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def calc_cagr_from_years_ago(series, years):
    if series is None or len(series) < 20:
        return None
    end_val = float(series.iloc[-1])
    if pd.isna(end_val) or end_val <= 0:
        return None

    try:
        idx = series.index
        if hasattr(idx, "tz") and idx.tz is not None:
            idx = idx.tz_localize(None)
        latest_dt = pd.Timestamp(idx[-1])
        target_dt = latest_dt - pd.DateOffset(years=years)
        eligible = series[idx <= target_dt]
        if eligible.empty:
            return None
        start_val = float(eligible.iloc[-1])
        if pd.isna(start_val) or start_val <= 0:
            return None
        return round(((end_val / start_val) ** (1 / years) - 1) * 100, 2)
    except Exception:
        days = int(years * 252)
        if len(series) <= days:
            return None
        start_val = float(series.iloc[-1 - days])
        if pd.isna(start_val) or start_val <= 0:
            return None
        return round(((end_val / start_val) ** (1 / years) - 1) * 100, 2)


def calc_pct_return(series, trading_days):
    if series is None or len(series) <= trading_days:
        return None
    start = series.iloc[-1 - trading_days]
    end = series.iloc[-1]
    if pd.isna(start) or pd.isna(end) or start <= 0:
        return None
    return round(((end / start) - 1) * 100, 2)


def get_currency_symbol(name, ticker):
    if "VIX" in name:
        return ""
    if "Yield" in name or "TNX" in ticker:
        return "%"
    if "INR" in name or ticker.endswith(".NS") or ticker.endswith(".BO"):
        return "₹"
    if "USD" in name or "Crude" in name or ticker in ["GC=F", "SI=F", "BZ=F", "EEM"]:
        return "$"
    return ""


def fetch_pe_ratio(ticker):
    for sym in [ticker] + VALUATION_PROXIES.get(ticker, []):
        try:
            pe = (yf.Ticker(sym).info or {}).get("trailingPE")
            if pe and float(pe) > 0:
                return round(float(pe), 2)
        except Exception:
            continue
    return None


def compute_bi_stance(pe, dist_200dma, r_1m, r_3m, sharpe, is_vol=False):
    if is_vol:
        if dist_200dma is not None and dist_200dma > 25:
            return "Elevated Fear", "Volatility well above 200-DMA"
        if dist_200dma is not None and dist_200dma < -15:
            return "Low Vol", "Implied volatility below 200-DMA"
        return "Normal Regime", "Volatility near baseline range"

    score = 0
    reasons = []

    if pe is not None:
        if pe < 18:
            score += 2
            reasons.append(f"P/E {pe:.1f}x cheap")
        elif pe <= 25:
            score += 1
            reasons.append(f"P/E {pe:.1f}x fair")
        elif pe > 32:
            score -= 2
            reasons.append(f"P/E {pe:.1f}x rich")
        else:
            score -= 1
            reasons.append(f"P/E {pe:.1f}x stretched")

    if dist_200dma is not None:
        if -12 <= dist_200dma <= 0 and (r_1m is not None and r_1m > 0):
            score += 2
            reasons.append("1M bounce near 200-DMA")
        elif 0 < dist_200dma <= 12:
            score += 1
            reasons.append("Above 200-DMA")
        elif dist_200dma > 16:
            score -= 2
            reasons.append("Extended >16% over 200-DMA")
        elif dist_200dma < -12:
            score -= 1
            reasons.append("Below 200-DMA")

    if r_3m is not None:
        if r_3m > 4:
            score += 1
            reasons.append("3M momentum positive")
        elif r_3m < -5:
            score -= 1
            reasons.append("3M momentum soft")

    if sharpe is not None:
        if sharpe >= 0.8:
            score += 1
        elif sharpe < -0.3:
            score -= 1

    reason_str = ", ".join(reasons[:2]) if reasons else "Balanced multi-factor read"

    if score >= 3:
        return "Strong Buy", reason_str
    if score == 2:
        return "Accumulate", reason_str
    if score in [0, 1]:
        return "Hold", reason_str
    if score == -1:
        return "Trim", reason_str
    return "Avoid", reason_str


def analyze_series(name, ticker, close, rf_rate=0.068, pe=None, currency="", is_vol=False):
    close = close.dropna()
    current_price = round(float(close.iloc[-1]), 2)

    r_1d = calc_pct_return(close, 1)
    r_1w = calc_pct_return(close, 5)
    r_1m = calc_pct_return(close, 21)
    r_3m = calc_pct_return(close, 63)
    r_1y = calc_pct_return(close, 252)
    r_3y_cagr = calc_cagr_from_years_ago(close, 3)
    r_5y_cagr = calc_cagr_from_years_ago(close, 5)

    recent_1y = close.tail(252)
    daily_ret = recent_1y.pct_change().dropna()
    ann_vol = round(float(daily_ret.std() * np.sqrt(252) * 100), 2) if len(daily_ret) > 10 else None

    sharpe = None
    if not is_vol and r_1y is not None and ann_vol and ann_vol > 0:
        sharpe = round(((r_1y / 100) - rf_rate) / (ann_vol / 100), 2)

    dma_200 = float(close.tail(200).mean()) if len(close) >= 200 else None
    dist_200dma = round(((current_price / dma_200) - 1) * 100, 2) if dma_200 else None

    rsi_14 = None
    if not is_vol and len(close) >= 15:
        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        if not pd.isna(rs.iloc[-1]):
            rsi_14 = round(float(100 - (100 / (1 + rs.iloc[-1]))), 1)

    high_52w = float(recent_1y.max())
    from_52w_high = round(((current_price / high_52w) - 1) * 100, 2) if high_52w > 0 else None

    stance_label, stance_reason = compute_bi_stance(pe, dist_200dma, r_1m, r_3m, sharpe, is_vol=is_vol)

    return {
        "name": name,
        "ticker": ticker,
        "currency": currency,
        "price": current_price,
        "1D": r_1d,
        "1W": r_1w,
        "1M": r_1m,
        "3M": r_3m,
        "1Y": r_1y,
        "3Y_CAGR": r_3y_cagr,
        "5Y_CAGR": r_5y_cagr,
        "volatility_1y": ann_vol,
        "sharpe_1y": sharpe,
        "dist_200dma": dist_200dma,
        "rsi_14": rsi_14,
        "from_52w_high": from_52w_high,
        "pe": None if is_vol else pe,
        "bi_stance": stance_label,
        "bi_reasoning": stance_reason,
        "bi_stance_full": f"{stance_label} | {stance_reason}",
    }


def analyze_ticker(name, ticker, category, rf_rate=0.068):
    try:
        hist = yf.Ticker(ticker).history(period="max", auto_adjust=True)
        if hist.empty or len(hist) < 20:
            return None, None

        close = hist["Close"].dropna()
        is_vol = category == "volatility_indices"
        is_equity = category in ["indian_equity", "indian_sectors", "global_indices"]
        pe_ratio = fetch_pe_ratio(ticker) if is_equity else None
        currency = get_currency_symbol(name, ticker)

        yoy_map = {}
        try:
            idx = close.index
            if hasattr(idx, "tz") and idx.tz is not None:
                idx = idx.tz_localize(None)
            s_clean = pd.Series(close.values, index=idx)
            years = sorted(s_clean.index.year.unique())
            for yr in years:
                if yr < 1995:
                    continue
                yr_slice = s_clean[s_clean.index.year == yr]
                prev_slice = s_clean[s_clean.index.year == (yr - 1)]
                if not yr_slice.empty and not prev_slice.empty:
                    p0 = float(prev_slice.iloc[-1])
                    p1 = float(yr_slice.iloc[-1])
                    if p0 > 0:
                        yoy_map[str(yr)] = round(((p1 / p0) - 1) * 100, 2)
        except Exception:
            pass

        row = analyze_series(name, ticker, close, rf_rate, pe_ratio, currency, is_vol=is_vol)
        row["yoy_returns"] = yoy_map
        return row, close
    except Exception as e:
        print(f"Error fetching {name} ({ticker}): {e}")
        return None, None


def _calc_mfapi_return(nav_rows, days_back):
    if not nav_rows or len(nav_rows) <= days_back:
        return None
    try:
        latest = float(nav_rows[0]["nav"])
        past = float(nav_rows[days_back]["nav"])
        if past <= 0:
            return None
        return round(((latest / past) - 1) * 100, 2)
    except Exception:
        return None


def _resolve_direct_growth_code(query, headers):
    """Searches MFapi.in by scheme name and picks the Direct Plan - Growth option."""
    try:
        resp = requests.get(
            "https://api.mfapi.in/mf/search",
            params={"q": query},
            headers=headers,
            timeout=12,
        )
        if resp.status_code != 200:
            return None
        matches = resp.json() or []
        # Strict match: must include 'direct' and 'growth', excluding 'idcw', 'dividend', 'bonus'
        for m in matches:
            nm = m.get("schemeName", "").lower()
            if (
                "direct" in nm
                and "growth" in nm
                and "idcw" not in nm
                and "dividend" not in nm
                and "bonus" not in nm
            ):
                return str(m.get("schemeCode"))
        # Secondary match: any Growth plan matching query
        for m in matches:
            nm = m.get("schemeName", "").lower()
            if "growth" in nm and "idcw" not in nm and "dividend" not in nm:
                return str(m.get("schemeCode"))
    except Exception as e:
        print(f"MFapi search error for '{query}': {e}")
    return None


def fetch_amfi_debt_funds():
    """Dynamically resolves and fetches genuine Direct-Growth Indian Debt & Liquid Mutual Funds."""
    results = []
    headers = {"User-Agent": "Mozilla/5.0"}

    for item in DEBT_FUND_QUERIES:
        query = item["query"]
        code = _resolve_direct_growth_code(query, headers)
        if not code:
            continue
        try:
            resp = requests.get(f"https://api.mfapi.in/mf/{code}", headers=headers, timeout=12)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            meta = payload.get("meta", {})
            nav_data = payload.get("data", [])
            if not nav_data:
                continue

            latest_nav = round(float(nav_data[0]["nav"]), 4)
            nav_date = nav_data[0].get("date", "")
            raw_name = meta.get("scheme_name", query)
            clean_name = re.sub(
                r"\s*-\s*Direct\s*(Plan)?\s*-\s*Growth.*$", "", raw_name, flags=re.I
            ).strip()

            results.append({
                "category": item["category"],
                "scheme_code": code,
                "scheme_name": f"{clean_name} (Direct - Growth)",
                "nav": latest_nav,
                "nav_date": nav_date,
                "1W": _calc_mfapi_return(nav_data, 5),
                "1M": _calc_mfapi_return(nav_data, 21),
                "3M": _calc_mfapi_return(nav_data, 63),
                "6M": _calc_mfapi_return(nav_data, 126),
                "1Y": _calc_mfapi_return(nav_data, 252),
            })
        except Exception as e:
            print(f"MFapi fetch error for {query} ({code}): {e}")

    return results


def fetch_rss_news(rss_config, max_per_feed=6):
    news_pool = {"india": [], "global": []}
    for region in ["india", "global"]:
        for source in rss_config.get(region, []):
            try:
                feed = feedparser.parse(source["url"])
                for entry in feed.entries[:max_per_feed]:
                    news_pool[region].append({
                        "source": source["name"],
                        "title": entry.get("title", "").strip(),
                        "link": entry.get("link", ""),
                        "published": entry.get("published", ""),
                        "region": region.upper(),
                    })
            except Exception as e:
                print(f"RSS error ({source['name']}): {e}")
    return news_pool


def run_fetch():
    cfg = load_config()
    rf_rate = cfg.get("macro_manual", {}).get("risk_free_rate_india", 0.068)

    snapshot = {
        "updated_at_ist": datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST"),
        "macro_manual": cfg.get("macro_manual", {}),
        "markets": {},
        "amfi_debt_funds": [],
        "raw_news": {},
        "verified_news": [],
        "ai_strategist": {},
    }

    series_cache = {}
    for category, tickers in cfg.get("benchmarks", {}).items():
        snapshot["markets"][category] = []
        for name, ticker in tickers.items():
            print(f"Fetching {name} ({ticker})...")
            data, close = analyze_ticker(name, ticker, category, rf_rate)
            if data:
                snapshot["markets"][category].append(data)
                series_cache[ticker] = close

    if "GC=F" in series_cache and "INR=X" in series_cache:
        try:
            gold_usd = series_cache["GC=F"]
            usdinr = series_cache["INR=X"]
            if hasattr(gold_usd.index, "tz") and gold_usd.index.tz is not None:
                gold_usd = pd.Series(gold_usd.values, index=gold_usd.index.tz_localize(None))
            if hasattr(usdinr.index, "tz") and usdinr.index.tz is not None:
                usdinr = pd.Series(usdinr.values, index=usdinr.index.tz_localize(None))
            aligned = pd.concat([gold_usd.rename("gold"), usdinr.rename("fx")], axis=1).ffill().dropna()
            if len(aligned) > 20:
                gold_inr_10g = (aligned["gold"] / 31.1034768) * aligned["fx"] * 10
                gold_inr_data = analyze_series(
                    "Gold (INR / 10g)", "GOLD_INR_10G", gold_inr_10g, rf_rate, currency="₹"
                )
                snapshot["markets"].setdefault("macro_commodities_fx", []).insert(0, gold_inr_data)
        except Exception as e:
            print(f"Gold INR calculation error: {e}")

    print("Fetching AMFI Indian Debt & Liquid Mutual Fund NAVs...")
    snapshot["amfi_debt_funds"] = fetch_amfi_debt_funds()

    print("Fetching Tier-1 RSS news feeds...")
    snapshot["raw_news"] = fetch_rss_news(cfg.get("rss_feeds", {}))

    os.makedirs("data", exist_ok=True)
    with open("data/market_snapshot.json", "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)

    print("Saved data/market_snapshot.json successfully.")
    return snapshot


if __name__ == "__main__":
    run_fetch()
