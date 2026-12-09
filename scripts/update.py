#!/usr/bin/env python3
"""Perskaičiuoja portfelį ir sugeneruoja data/portfolio.json, kurį rodo svetainė.

Naudojimas:
    python scripts/update.py          # tikros kainos iš Yahoo Finance (yfinance)
    python scripts/update.py --demo   # sugeneruotos kainos (testavimui be interneto)

Įvestis (redaguojate jūs):
    config.json               – nustatymai
    data/transactions.csv     – visi sandoriai
    data/positions.csv        – turimų pozicijų pavadinimai, tikslinės kainos, tezės
    data/watchlist.csv        – stebimų akcijų sąrašas
"""
from __future__ import annotations

import json
import math
import sys
import zlib
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TRADING_DAYS = 252
DEMO = "--demo" in sys.argv

FLOW_TYPES = {"BUY", "SELL", "DIVIDEND", "DEPOSIT", "WITHDRAW", "FEE", "INTEREST"}


# ----------------------------------------------------------------- įvestis
def read_csv(name: str) -> pd.DataFrame:
    path = DATA / name
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path, comment="#", dtype=str, keep_default_na=False)
    df.columns = [c.strip().lower() for c in df.columns]
    return df.apply(lambda col: col.str.strip())


def num(x, default=np.nan) -> float:
    if x is None or (isinstance(x, str) and x.strip() == ""):
        return default
    try:
        return float(str(x).replace(",", "."))
    except ValueError:
        return default


def load_transactions(base: str) -> pd.DataFrame:
    tx = read_csv("transactions.csv")
    if tx.empty:
        sys.exit("data/transactions.csv tuščias – įrašykite bent vieną sandorį.")
    parsed = pd.to_datetime(tx["date"], format="%Y-%m-%d", errors="coerce")
    if parsed.isna().any():
        bad_rows = [i + 2 for i in parsed[parsed.isna()].index]
        sys.exit(f"Neteisinga data eilutėse {bad_rows}: naudokite formatą YYYY-MM-DD.")
    tx["date"] = parsed.dt.normalize()
    tx["type"] = tx["type"].str.upper()
    bad = set(tx["type"]) - FLOW_TYPES
    if bad:
        sys.exit(f"Nežinomas sandorio tipas: {bad}. Galimi: {sorted(FLOW_TYPES)}")
    for c in ("quantity", "price", "fee"):
        tx[c] = tx[c].map(num)
    tx["fee"] = tx["fee"].fillna(0.0)
    tx["currency"] = tx["currency"].replace("", base).str.strip()
    tx["ticker"] = tx["ticker"].str.upper()
    for i, r in tx.iterrows():
        if r["type"] in ("BUY", "SELL") and (not r["ticker"] or not (r["quantity"] > 0) or not (r["price"] > 0)):
            sys.exit(f"Eilutė {i + 2}: BUY/SELL reikia ticker, quantity > 0 ir price > 0.")
    return tx.sort_values("date", kind="stable").reset_index(drop=True)


# ----------------------------------------------------------------- kainos
def fx_ticker(cur: str, base: str) -> str:
    return f"{cur}{base}=X"


def norm_currency(cur: str) -> tuple[str, float]:
    """Yahoo kai kurias biržas kotiruoja centais (GBp, ZAc, ILA)."""
    if cur in ("GBp", "GBX"):
        return "GBP", 0.01
    if cur in ("ZAc",):
        return "ZAR", 0.01
    if cur in ("ILA",):
        return "ILS", 0.01
    return cur.upper(), 1.0


def fetch_prices(tickers: list[str], start: pd.Timestamp, adjusted: bool = False) -> pd.DataFrame:
    tickers = sorted(set(t for t in tickers if t))
    if not tickers:
        return pd.DataFrame()
    if DEMO:
        return demo_prices(tickers, start)
    import yfinance as yf

    raw = yf.download(tickers, start=start.strftime("%Y-%m-%d"), auto_adjust=adjusted,
                      progress=False, group_by="column", threads=True)
    if raw.empty:
        print("ĮSPĖJIMAS: Yahoo negrąžino kainų.", file=sys.stderr)
        return pd.DataFrame(columns=tickers)
    close = raw["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(tickers[0])
    close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
    missing = [t for t in tickers if t not in close.columns or close[t].dropna().empty]
    if missing:
        print(f"ĮSPĖJIMAS: nerasta kainų: {missing} (patikrinkite Yahoo tickerį)", file=sys.stderr)
    return close


SECTOR_LT = {
    "Technology": "Technologijos", "Healthcare": "Sveikatos priežiūra", "Financial Services": "Finansai",
    "Consumer Cyclical": "Cikliškos vartojimo prekės", "Consumer Defensive": "Būtinosios vartojimo prekės",
    "Communication Services": "Komunikacijos paslaugos", "Industrials": "Pramonė", "Energy": "Energetika",
    "Utilities": "Komunalinės paslaugos", "Real Estate": "Nekilnojamasis turtas", "Basic Materials": "Žaliavos",
}


def fetch_sectors(tickers: list[str]) -> dict[str, str]:
    """Sektorius iš Yahoo, jei positions.csv jo nenurodyta. ETF -> „ETF / fondai“."""
    if DEMO or not tickers:
        return {}
    import yfinance as yf

    out = {}
    for t in tickers:
        try:
            info = yf.Ticker(t).info or {}
            if info.get("quoteType") in ("ETF", "MUTUALFUND"):
                out[t] = "ETF / fondai"
            elif info.get("sector"):
                out[t] = SECTOR_LT.get(info["sector"], info["sector"])
        except Exception as e:
            print(f"ĮSPĖJIMAS: nepavyko gauti {t} sektoriaus: {e}", file=sys.stderr)
    return out


def fetch_splits(tickers: list[str]) -> dict[str, pd.Series]:
    if DEMO:
        return {}
    import yfinance as yf

    out = {}
    for t in tickers:
        try:
            s = yf.Ticker(t).splits
            if s is not None and len(s):
                s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
                out[t] = s
        except Exception as e:  # tinklo klaidos neturi sustabdyti viso atnaujinimo
            print(f"ĮSPĖJIMAS: nepavyko gauti {t} splitų: {e}", file=sys.stderr)
    return out


def demo_prices(tickers: list[str], start: pd.Timestamp) -> pd.DataFrame:
    idx = pd.bdate_range(start - pd.Timedelta(days=400), pd.Timestamp(date.today()))
    out = {}
    for t in tickers:
        rng = np.random.default_rng(zlib.crc32(t.encode()))
        if t.endswith("=X"):
            base_lvl = {"USD": 0.92, "DKK": 0.134, "GBP": 1.17}.get(t[:3], 1.0)
            r = rng.normal(0, 0.004, len(idx))
            out[t] = base_lvl * np.exp(np.cumsum(r))
        else:
            lvl = {"AAPL": 230, "IWDA.AS": 95, "ASML.AS": 700, "MSFT": 400, "IGN1L.VS": 18,
                   "NVDA": 130, "GOOGL": 170, "NOVO-B.CO": 500, "TEL1L.VS": 2.2}.get(t, 100)
            r = rng.normal(0.0004, 0.016, len(idx))
            out[t] = lvl * np.exp(np.cumsum(r) - np.cumsum(r)[len(idx) // 3])
    return pd.DataFrame(out, index=idx)


# ----------------------------------------------------------------- metrikos
def max_drawdown(idx: pd.Series) -> tuple[float, pd.Series]:
    dd = idx / idx.cummax() - 1
    return float(dd.min()) if len(dd) else 0.0, dd


def risk_metrics(r: pd.Series, rf: float, bench: pd.Series | None = None) -> dict:
    r = r.dropna()
    n = len(r)
    if n < 2:
        return {}
    idx = (1 + r).cumprod()
    total = float(idx.iloc[-1] - 1)
    days = (r.index[-1] - r.index[0]).days or 1
    years = days / 365.25
    cagr = float((1 + total) ** (1 / years) - 1) if years >= 1 else None  # < 1 m. neanualizuojame
    rf_d = (1 + rf) ** (1 / TRADING_DAYS) - 1
    ex = r - rf_d
    vol = float(r.std(ddof=1) * math.sqrt(TRADING_DAYS))
    sharpe = float(ex.mean() / r.std(ddof=1) * math.sqrt(TRADING_DAYS)) if r.std(ddof=1) > 0 else None
    downside = math.sqrt(float((np.minimum(ex, 0) ** 2).mean())) * math.sqrt(TRADING_DAYS)
    sortino = float(ex.mean() * TRADING_DAYS / downside) if downside > 0 else None
    mdd, _ = max_drawdown(pd.concat([pd.Series([1.0]), idx]).reset_index(drop=True))
    ann_ret = float((1 + total) ** (TRADING_DAYS / n) - 1)
    m = {
        "total_return": total,
        "cagr": cagr,
        "volatility": vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": mdd,
        "calmar": float(ann_ret / abs(mdd)) if mdd < 0 else None,
        "best_day": float(r.max()),
        "worst_day": float(r.min()),
        "positive_days": float((r > 0).mean()),
        "days": int(n),
        "years": round(years, 2),
    }
    if bench is not None:
        j = pd.concat([r, bench], axis=1, join="inner").dropna()
        if len(j) > 20 and j.iloc[:, 1].var() > 0:
            cov = np.cov(j.iloc[:, 0], j.iloc[:, 1], ddof=1)
            beta = cov[0, 1] / cov[1, 1]
            alpha_d = (j.iloc[:, 0] - rf_d).mean() - beta * (j.iloc[:, 1] - rf_d).mean()
            diff = j.iloc[:, 0] - j.iloc[:, 1]
            te = diff.std(ddof=1) * math.sqrt(TRADING_DAYS)
            m.update({
                "beta": float(beta),
                "alpha": float(alpha_d * TRADING_DAYS),
                "correlation": float(j.corr().iloc[0, 1]),
                "tracking_error": float(te),
                "information_ratio": float(diff.mean() * TRADING_DAYS / te) if te > 0 else None,
            })
    return m


def xirr(flows: list[tuple[pd.Timestamp, float]]) -> float | None:
    """Pinigais svertinė grąža. flows: (data, suma); įnašai neigiami, galutinė vertė teigiama."""
    flows = [(d, a) for d, a in flows if abs(a) > 1e-9]
    if len(flows) < 2 or not (any(a < 0 for _, a in flows) and any(a > 0 for _, a in flows)):
        return None
    t0 = flows[0][0]
    ts = np.array([(d - t0).days / 365.25 for d, _ in flows])
    am = np.array([a for _, a in flows])

    def npv(rate):
        return float(np.sum(am / (1 + rate) ** ts))

    lo, hi = -0.9999, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def period_return(idx: pd.Series, start: pd.Timestamp) -> float | None:
    before = idx[idx.index < start]
    if before.empty:
        return None if idx.index[0] > start + pd.Timedelta(days=7) else float(idx.iloc[-1] / 1.0 - 1)
    return float(idx.iloc[-1] / before.iloc[-1] - 1)


def clean(o):
    """NaN/inf -> None, numpy -> python, kad JSON būtų validus."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else round(f, 6)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d")
    return o


# ----------------------------------------------------------------- pagrindinė dalis
def main() -> None:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    base = cfg.get("base_currency", "EUR").upper()
    rf = float(cfg.get("risk_free_rate", 0.0))
    show_amounts = bool(cfg.get("show_amounts", False))
    bench_cfg = cfg.get("benchmark") or {}
    bench_t = bench_cfg.get("ticker", "")

    tx = load_transactions(base)
    meta = read_csv("positions.csv")
    meta = {r["ticker"].upper(): r for _, r in meta.iterrows()} if not meta.empty else {}
    wl = read_csv("watchlist.csv")

    start = tx["date"].min()
    today = pd.Timestamp(date.today())
    dates = pd.bdate_range(start, today)

    # Instrumento kotiravimo valiuta = valiuta, nurodyta jo sandoriuose.
    inst_cur: dict[str, str] = {}
    for _, r in tx[tx["type"].isin(["BUY", "SELL"])].iterrows():
        inst_cur.setdefault(r["ticker"], r["currency"])
    wl_cur = {r["ticker"].upper(): (r.get("currency") or base) for _, r in wl.iterrows()} if not wl.empty else {}
    instruments = sorted(inst_cur)
    wl_tickers = sorted(wl_cur)

    currencies = {norm_currency(c)[0] for c in list(inst_cur.values()) + list(wl_cur.values()) + list(tx["currency"])}
    currencies.add(norm_currency(bench_cfg.get("currency", base))[0])
    fx_tickers = [fx_ticker(c, base) for c in sorted(currencies) if c != base]

    hist_start = min(start, today - pd.Timedelta(days=400))
    px = fetch_prices(instruments + wl_tickers + fx_tickers, hist_start)
    bench_px = fetch_prices([bench_t], hist_start, adjusted=True) if bench_t else pd.DataFrame()
    px = px.reindex(px.index.union(dates)).sort_index().ffill()

    def fx_series(cur: str) -> pd.Series:
        c, mult = norm_currency(cur)
        if c == base:
            return pd.Series(mult, index=px.index)
        t = fx_ticker(c, base)
        if t not in px or px[t].dropna().empty:
            sys.exit(f"Nėra valiutos kurso {t}.")
        return px[t].bfill() * mult

    fx_cache: dict[str, pd.Series] = {}

    def fx(cur: str) -> pd.Series:
        if cur not in fx_cache:
            fx_cache[cur] = fx_series(cur)
        return fx_cache[cur]

    def fx_at(cur: str, d: pd.Timestamp) -> float:
        s = fx(cur)
        v = s.asof(d)
        return float(v) if not pd.isna(v) else float(s.dropna().iloc[0])

    # Splitai: perskaičiuojame senus sandorius į dabartinį (splitais koreguotą) pagrindą.
    splits = fetch_splits(instruments)
    for t, s in splits.items():
        for sd, ratio in s.items():
            if ratio and ratio > 0:
                m = (tx["ticker"] == t) & (tx["date"] < sd) & tx["type"].isin(["BUY", "SELL"])
                tx.loc[m, "quantity"] *= ratio
                tx.loc[m, "price"] /= ratio

    # ------------- dienos simuliacija
    qty = {t: 0.0 for t in instruments}
    cost_base = {t: 0.0 for t in instruments}   # vidutinės savikainos metodas
    cost_local = {t: 0.0 for t in instruments}
    realized = {t: 0.0 for t in instruments}
    dividends = {t: 0.0 for t in instruments}
    fees_total = 0.0
    first_buy: dict[str, pd.Timestamp] = {}
    cash = 0.0
    nav_l, flow_l, invested_l = [], [], []
    ext_flows: list[tuple[pd.Timestamp, float]] = []
    invested = 0.0
    tx_by_day = {d: g for d, g in tx.groupby("date")}
    # sandoriai savaitgalį priskiriami kitai darbo dienai
    for d in list(tx_by_day):
        if d not in dates:
            nd = dates[dates.searchsorted(d)] if dates.searchsorted(d) < len(dates) else dates[-1]
            tx_by_day[nd] = pd.concat([tx_by_day.get(nd, pd.DataFrame()), tx_by_day.pop(d)])

    def price_base(t: str, d: pd.Timestamp, fallback: float | None = None) -> float:
        v = px[t].get(d, np.nan) if t in px else np.nan
        if pd.isna(v):
            v = fallback if fallback is not None else 0.0
        return float(v) * fx_at(inst_cur[t], d)

    last_tx_price: dict[str, float] = {}
    for d in dates:
        flow = 0.0
        for _, r in (tx_by_day.get(d, pd.DataFrame())).iterrows():
            typ, t, cur = r["type"], r["ticker"], r["currency"]
            rate = fx_at(cur, d)
            fee = r["fee"] * rate
            fees_total += fee
            if typ == "BUY":
                gross = r["quantity"] * r["price"] * rate
                cash -= gross + fee
                qty[t] += r["quantity"]
                cost_base[t] += gross + fee
                cost_local[t] += r["quantity"] * r["price"] + r["fee"]
                first_buy.setdefault(t, d)
                last_tx_price[t] = r["price"]
            elif typ == "SELL":
                q = min(r["quantity"], qty[t]) if qty[t] > 0 else r["quantity"]
                avg_b = cost_base[t] / qty[t] if qty[t] else 0
                avg_l = cost_local[t] / qty[t] if qty[t] else 0
                proceeds = q * r["price"] * rate - fee
                cash += proceeds
                realized[t] += proceeds - avg_b * q
                cost_base[t] -= avg_b * q
                cost_local[t] -= avg_l * q
                qty[t] -= q
                if qty[t] < 1e-9:
                    qty[t], cost_base[t], cost_local[t] = 0.0, 0.0, 0.0
                last_tx_price[t] = r["price"]
            elif typ in ("DIVIDEND", "INTEREST"):
                amt = r["price"] * rate
                cash += amt
                if t in dividends:
                    dividends[t] += amt
            elif typ == "FEE":
                cash -= r["price"] * rate
            elif typ == "DEPOSIT":
                amt = r["price"] * rate
                cash += amt
                flow += amt
            elif typ == "WITHDRAW":
                amt = r["price"] * rate
                cash -= amt
                flow -= amt
            if cash < -1e-6:  # pirkimas be įnašo -> automatinis įnašas
                flow += -cash
                cash = 0.0
        if abs(flow) > 1e-9:
            ext_flows.append((d, -flow))
            invested += flow
        holdings = sum(q * price_base(t, d, last_tx_price.get(t)) for t, q in qty.items() if q)
        nav_l.append(cash + holdings)
        flow_l.append(flow)
        invested_l.append(invested)

    nav = pd.Series(nav_l, index=dates)
    flows = pd.Series(flow_l, index=dates)
    denom = nav.shift(1).fillna(0) + flows
    r = (nav / denom - 1).where(denom > 1e-9)
    r = r.dropna()
    r = r[r.index >= r.index[0]] if len(r) else r
    twr = (1 + r).cumprod()

    # lyginamasis indeksas bazine valiuta
    bench_r = None
    bench_idx = None
    if bench_t and not bench_px.empty and bench_t in bench_px:
        b = bench_px[bench_t].reindex(bench_px.index.union(dates)).sort_index().ffill()
        b = (b * fx(bench_cfg.get("currency", base)).reindex(b.index).ffill().bfill()).reindex(dates)
        bench_r = b.pct_change().reindex(r.index)
        if len(r):
            bench_r.iloc[0] = 0.0
            bench_idx = (1 + bench_r.fillna(0)).cumprod()

    metrics = risk_metrics(r, rf, bench_r)
    bench_metrics = risk_metrics(bench_r.dropna(), rf) if bench_r is not None else {}
    last_d = dates[-1]
    terminal = ext_flows + [(last_d, float(nav.iloc[-1]))]
    metrics["xirr"] = xirr(terminal)

    periods = {
        "1M": last_d - pd.DateOffset(months=1),
        "3M": last_d - pd.DateOffset(months=3),
        "6M": last_d - pd.DateOffset(months=6),
        "YTD": pd.Timestamp(last_d.year, 1, 1),
        "1Y": last_d - pd.DateOffset(years=1),
    }
    period_returns = {
        k: {"portfolio": period_return(twr, v) if len(twr) else None,
            "benchmark": period_return(bench_idx, v) if bench_idx is not None else None}
        for k, v in periods.items()
    }
    period_returns["ALL"] = {"portfolio": metrics.get("total_return"),
                             "benchmark": bench_metrics.get("total_return")}

    # mėnesių grąža
    monthly = []
    if len(twr):
        me = twr.resample("ME").last()
        prev = pd.concat([pd.Series([1.0], index=[me.index[0] - pd.offsets.MonthEnd(1)]), me])
        mr = (prev / prev.shift(1) - 1).dropna()
        bme = bench_idx.resample("ME").last() if bench_idx is not None else None
        if bme is not None:
            bprev = pd.concat([pd.Series([1.0], index=[bme.index[0] - pd.offsets.MonthEnd(1)]), bme])
            bmr = (bprev / bprev.shift(1) - 1).dropna()
        for d, v in mr.items():
            monthly.append({"year": d.year, "month": d.month, "r": v,
                            "b": float(bmr.get(d, np.nan)) if bme is not None else None})

    # ------------- pozicijos
    nav_now = float(nav.iloc[-1])
    positions, closed = [], []
    held = [t for t in instruments if qty[t] > 0]
    sector_of = {t: (meta[t].get("sector") or "").strip() if t in meta else "" for t in held}
    sector_of.update({t: v for t, v in fetch_sectors([t for t in held if not sector_of[t]]).items()})
    for t in instruments:
        m = meta.get(t, {})
        name = (m.get("name") if hasattr(m, "get") else None) or t
        target = num(m.get("target_price")) if hasattr(m, "get") else np.nan
        thesis = (m.get("thesis") if hasattr(m, "get") else "") or ""
        cur = inst_cur[t]
        s = px[t].dropna() if t in px else pd.Series(dtype=float)
        last_px = float(s.iloc[-1]) if len(s) else last_tx_price.get(t, np.nan)
        prev_px = float(s.iloc[-2]) if len(s) > 1 else np.nan
        if qty[t] > 0:
            mv = qty[t] * last_px * fx_at(cur, last_d)
            avg_local = cost_local[t] / qty[t]
            positions.append({
                "ticker": t, "name": name, "currency": cur, "thesis": thesis,
                "sector": sector_of.get(t) or "Nenurodyta",
                "since": first_buy.get(t),
                "price": last_px, "day_change": last_px / prev_px - 1 if prev_px else None,
                "avg_cost": avg_local,
                "target_price": target, "upside": target / last_px - 1 if target and last_px else None,
                "weight": mv / nav_now if nav_now else None,
                "unrealized_pct": mv / cost_base[t] - 1 if cost_base[t] else None,
                "total_return_pct": (mv + realized[t] + dividends[t]) / cost_base[t] - 1 if cost_base[t] else None,
                "quantity": qty[t], "market_value": mv,
                "unrealized": mv - cost_base[t], "realized": realized[t], "dividends": dividends[t],
            })
        else:
            closed.append({"ticker": t, "name": name, "currency": cur,
                           "realized": realized[t], "dividends": dividends[t]})
    positions.sort(key=lambda p: -(p["weight"] or 0))
    cash_weight = (nav_l[-1] - sum(p["market_value"] for p in positions)) / nav_now if nav_now else 0

    def group(key) -> list[dict]:
        acc: dict[str, float] = {}
        for p in positions:
            k = key(p)
            acc[k] = acc.get(k, 0.0) + (p["weight"] or 0)
        if cash_weight > 0.0005:
            k = "Grynieji" if key is not cur_key else base
            acc[k] = acc.get(k, 0.0) + cash_weight
        return [{"label": k, "weight": v} for k, v in sorted(acc.items(), key=lambda kv: -kv[1])]

    def cur_key(p):
        return norm_currency(p["currency"])[0]

    allocation = {
        "position": group(lambda p: p["ticker"]),
        "sector": group(lambda p: p["sector"]),
        "currency": group(cur_key),
    }

    # ------------- stebimų sąrašas
    watch = []
    for _, w in (wl.iterrows() if not wl.empty else []):
        t = w["ticker"].upper()
        s = px[t].dropna() if t in px else pd.Series(dtype=float)
        last_px = float(s.iloc[-1]) if len(s) else None
        prev_px = float(s.iloc[-2]) if len(s) > 1 else None
        y = s[s.index > today - pd.Timedelta(days=365)]
        target, buy_below = num(w.get("target_price")), num(w.get("buy_below"))
        added = w.get("added") or ""
        added_px = float(s.asof(pd.Timestamp(added))) if added and len(s) and pd.Timestamp(added) >= s.index[0] else None
        watch.append({
            "ticker": t, "name": w.get("name") or t, "currency": w.get("currency") or base,
            "thesis": w.get("thesis", ""), "added": added,
            "price": last_px,
            "day_change": last_px / prev_px - 1 if last_px and prev_px else None,
            "target_price": target, "buy_below": buy_below,
            "upside": target / last_px - 1 if last_px and target else None,
            "to_buy_zone": buy_below / last_px - 1 if last_px and buy_below else None,
            "in_buy_zone": bool(last_px and buy_below and last_px <= buy_below),
            "since_added": last_px / added_px - 1 if last_px and added_px else None,
            "high_52w": float(y.max()) if len(y) else None,
            "low_52w": float(y.min()) if len(y) else None,
            "spark": [round(float(v), 4) for v in y.iloc[::5].tolist()] if len(y) else [],
        })

    # ------------- sandorių žurnalas
    log = []
    for _, t in tx.iloc[::-1].iterrows():
        row = {"date": t["date"], "type": t["type"], "ticker": t["ticker"], "currency": t["currency"],
               "price": t["price"] if t["type"] in ("BUY", "SELL") else None, "note": t.get("note", "")}
        if show_amounts:
            row["quantity"] = t["quantity"]
            row["amount"] = t["price"] if t["type"] not in ("BUY", "SELL") else t["quantity"] * t["price"]
        if t["type"] in ("DEPOSIT", "WITHDRAW") and not show_amounts:
            continue
        log.append(row)

    dd_val, dd = max_drawdown(twr) if len(twr) else (0, pd.Series(dtype=float))
    history = {
        "dates": [d.strftime("%Y-%m-%d") for d in twr.index],
        "portfolio": (twr - 1).tolist(),
        "benchmark": (bench_idx - 1).reindex(twr.index).tolist() if bench_idx is not None else None,
        "drawdown": dd.tolist(),
    }
    summary = {
        "positions_count": len(positions),
        "cash_weight": cash_weight,
        "start_date": start,
        "fees_total": fees_total if show_amounts else None,
    }
    if show_amounts:
        history["value"] = nav.reindex(twr.index).tolist()
        history["invested"] = pd.Series(invested_l, index=dates).reindex(twr.index).tolist()
        summary.update({
            "value": nav_now,
            "invested": invested,
            "profit": nav_now - invested,
            "cash": nav_l[-1] - sum(p["market_value"] for p in positions),
            "realized": sum(realized.values()),
            "dividends": sum(dividends.values()),
        })
    else:
        for p in positions:
            for k in ("quantity", "market_value", "unrealized", "realized", "dividends"):
                p.pop(k, None)
        for c in closed:
            c.pop("realized"), c.pop("dividends")

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "as_of": last_d,
        "demo": DEMO,
        "config": {k: cfg.get(k) for k in ("site_title", "author", "subtitle", "base_currency", "contact")}
        | {"benchmark": bench_cfg.get("name") or bench_t, "risk_free_rate": rf, "show_amounts": show_amounts},
        "summary": summary,
        "metrics": metrics,
        "benchmark_metrics": bench_metrics,
        "period_returns": period_returns,
        "monthly": monthly,
        "history": history,
        "positions": positions,
        "closed_positions": closed,
        "allocation": allocation,
        "watchlist": watch,
        "transactions": log,
    }
    (DATA / "portfolio.json").write_text(json.dumps(clean(out), ensure_ascii=False, separators=(",", ":")),
                                         encoding="utf-8")
    tr = metrics.get("total_return")
    print(f"OK: {len(positions)} pozicijos, {len(watch)} stebimos, "
          f"grąža {tr:.2%}" if tr is not None else "OK", f"→ {DATA / 'portfolio.json'}")


if __name__ == "__main__":
    main()
