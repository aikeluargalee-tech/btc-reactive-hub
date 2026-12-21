#!/usr/bin/env python3
"""Phase 3 Non-Price Lightning Sentinel & Sanitized Remote Status Exporter.

Independent of price triggers (Trigger A). Runs every 5-15 min (or --once) using pure stdlib:
  1. L13 Chain-Split Canary: mempool.space vs blockstream.info tip height & hash.
  2. L15 Stablecoin Depeg Sensor: Kraken USDTZUSD + Coinbase USDT-USD + Bitstamp USDCUSD (>=100 bps).
  3. L10/L11/L13/L16 T1 Core Incident Check: btc-news-radar latest_news.json (future maint. filtered).

Outputs a strictly sanitized, token-free, balance-free JSON summary matching btc-trio-cockpit's
CORTEX_REMOTE_URL allowlist (`built_ts`, `evaluated_utc`, `alarm_state`, `summary`, `telegram_active`, `gaps`).
Optional Telegram push activates ONLY when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from engine import (
    CORE_PLATFORM_TERMS,
    CRITICAL_PROTOCOL_TERMS,
    DEPEG_TERMS,
    INSOLVENCY_TERMS,
    SOURCES,
    _classify_news,
    fmt_iso_utc,
    fmt_sgt,
    fmt_utc,
)

UTC = dt.timezone.utc
UA = {"User-Agent": "btc-lightning-sentinel/1.0 (+non-price-tripwire)"}
DEPEG_BPS_THRESHOLD = 100.0  # 1.0% depeg on >=2 Tier-1 venues
COOLDOWN_SEC = 3600


def _get_json(url: str, timeout: int = 12) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _get_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace").strip()


def check_l13_tip_canary() -> dict[str, Any]:
    mp_h = bs_h = None
    mp_hash = bs_hash = None
    try:
        hs = _get_text("https://mempool.space/api/blocks/tip/height")
        mp_h = int(hs) if hs.isdigit() else None
        hh = _get_text("https://mempool.space/api/blocks/tip/hash")
        mp_hash = hh.lower() if len(hh) == 64 else None
    except Exception:
        pass
    try:
        hs = _get_text("https://blockstream.info/api/blocks/tip/height")
        bs_h = int(hs) if hs.isdigit() else None
        hh = _get_text("https://blockstream.info/api/blocks/tip/hash")
        bs_hash = hh.lower() if len(hh) == 64 else None
    except Exception:
        pass
    if mp_h is not None and bs_h is not None and mp_hash and bs_hash:
        diff = abs(mp_h - bs_h)
        same = mp_hash == bs_hash
        split = bool(diff >= 2 or (diff == 0 and not same))
        return {"ok": True, "mempool_height": mp_h, "blockstream_height": bs_h, "diff": diff, "hashes_match": same, "split_alert": split}
    return {"ok": False, "mempool_height": mp_h, "blockstream_height": bs_h, "diff": None, "hashes_match": None, "split_alert": None}


def evaluate_stablecoin_pegs(prices: dict[str, float | None], threshold_bps: float = DEPEG_BPS_THRESHOLD) -> dict[str, Any]:
    breaches: list[str] = []
    devs: dict[str, float] = {}
    for venue, px in prices.items():
        if px is None or px <= 0:
            continue
        dev_bps = round((px - 1.0) * 10_000.0, 1)
        devs[venue] = dev_bps
        if abs(dev_bps) >= threshold_bps:
            breaches.append(f"{venue} ({dev_bps:+.0f} bps)")
    return {
        "venues_checked": len(devs),
        "deviations_bps": devs,
        "breaches": breaches,
        "depeg_alert": len(breaches) >= 2,
        "single_venue_warn": len(breaches) == 1,
    }


def check_l15_stablecoins() -> dict[str, Any]:
    prices: dict[str, float | None] = {}
    try:
        cb = _get_json("https://api.exchange.coinbase.com/products/USDT-USD/ticker")
        prices["coinbase_usdt"] = float(cb["price"]) if cb.get("price") else None
    except Exception:
        prices["coinbase_usdt"] = None
    try:
        kr = _get_json("https://api.kraken.com/0/public/Ticker?pair=USDTZUSD")
        res = next(iter((kr.get("result") or {}).values()))
        prices["kraken_usdt"] = float(res["c"][0])
    except Exception:
        prices["kraken_usdt"] = None
    try:
        bs = _get_json("https://www.bitstamp.net/api/v2/ticker/usdcusd/")
        prices["bitstamp_usdc"] = float(bs["last"]) if bs.get("last") else None
    except Exception:
        prices["bitstamp_usdc"] = None
    return evaluate_stablecoin_pegs(prices)


def evaluate_sentinel_status(
    *,
    tip: dict[str, Any],
    pegs: dict[str, Any],
    news_latest: dict[str, Any] | None,
    now_ts: float,
    telegram_active: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """Build sanitized public_status.json + list of alert messages."""
    gaps: list[str] = []
    alerts: list[str] = []
    alarm_state = "CALM"

    if not tip.get("ok"):
        gaps.append("l13_tip_canary")
    elif tip.get("split_alert"):
        alarm_state = "STORM"
        alerts.append(f"[L13 STORM] Chain-split canary: mempool={tip['mempool_height']} vs blockstream={tip['blockstream_height']} (diff={tip['diff']})")

    if pegs.get("venues_checked", 0) < 2:
        gaps.append("l15_stablecoin_rails")
    if pegs.get("depeg_alert"):
        alarm_state = "STORM"
        alerts.append(f"[L15 STORM] Multi-venue stablecoin depeg >=100 bps: {', '.join(pegs['breaches'])}")
    elif pegs.get("single_venue_warn") and alarm_state == "CALM":
        alarm_state = "WATCH"
        alerts.append(f"[L15 WATCH] Single-venue peg deviation: {', '.join(pegs['breaches'])}")

    if news_latest is None:
        gaps.append("news_radar")
    else:
        _, lgt_items, _ = _classify_news(news_latest, now_ts, lookback_h=24.0)
        for it in lgt_items:
            if it["source_tier"] != "T1":
                continue
            tl = it["title"].lower()
            if it["lane"] == "L10" and any(k in tl for k in INSOLVENCY_TERMS):
                alarm_state = "STORM"
                alerts.append(f"[L10 STORM] {it['title']}")
            elif it["lane"] == "L15" and any(k in tl for k in DEPEG_TERMS):
                alarm_state = "STORM"
                alerts.append(f"[L15 STORM] {it['title']}")
            elif it["lane"] == "L13" and any(k in tl for k in CRITICAL_PROTOCOL_TERMS):
                alarm_state = "STORM"
                alerts.append(f"[L13 STORM] {it['title']}")
            elif alarm_state == "CALM" and any(k in tl for k in CORE_PLATFORM_TERMS):
                alarm_state = "WATCH"

    if alerts:
        summary = alerts[0][:240]
    else:
        h = tip.get("mempool_height") or "?"
        devs = pegs.get("deviations_bps") or {}
        peg_txt = ", ".join(f"{k}:{v:+.0f}bps" for k, v in sorted(devs.items())) or "no peg data"
        summary = f"L13 tip #{h} OK · L15 {peg_txt} · non-price sentinel {alarm_state}"[:240]

    public_status = {
        "schema_version": "1.0",
        "built_ts": round(now_ts, 0),
        "evaluated_utc": fmt_iso_utc(now_ts),
        "evaluated_sgt": fmt_sgt(now_ts),
        "alarm_state": alarm_state,
        "summary": summary,
        "telegram_active": bool(telegram_active),
        "gaps": gaps,
    }
    return public_status, alerts


def send_telegram(token: str, chat_id: str, text: str) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            return r.status == 200
    except Exception:
        return False


def _should_send(state_path: Path, key: str, now_ts: float) -> bool:
    state: dict[str, float] = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    if now_ts - float(state.get(key, 0.0)) < COOLDOWN_SEC:
        return False
    state[key] = now_ts
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return True


def run_once(out_path: Path, state_path: Path) -> int:
    now_ts = dt.datetime.now(UTC).timestamp()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    tg_active = bool(token and chat_id)

    tip = check_l13_tip_canary()
    pegs = check_l15_stablecoins()
    try:
        news_latest = _get_json(SOURCES["news"]["latest_url"])
    except Exception:
        news_latest = None

    pub, alerts = evaluate_sentinel_status(
        tip=tip, pegs=pegs, news_latest=news_latest, now_ts=now_ts, telegram_active=tg_active
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(pub, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, out_path)

    sent = 0
    if tg_active and alerts:
        for msg in alerts[:3]:
            key = msg[:64]
            if _should_send(state_path, key, now_ts):
                full_msg = f"{msg}\n{fmt_utc(now_ts)} / {fmt_sgt(now_ts)}"
                if send_telegram(token, chat_id, full_msg):
                    sent += 1

    print(
        f"Sentinel | {fmt_utc(now_ts)} / {fmt_sgt(now_ts)} | "
        f"state={pub['alarm_state']} | alerts={len(alerts)} sent={sent} tg={tg_active} | "
        f"summary={pub['summary']}"
    )
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Non-price Lightning sentinel & sanitized status exporter.")
    p.add_argument("--out", default="data/public_status.json")
    p.add_argument("--cooldown-file", default="data/sentinel_cooldown.json")
    p.add_argument("--interval", type=int, default=600, help="Loop interval seconds (default 600 = 10 min)")
    p.add_argument("--once", action="store_true")
    args = p.parse_args()
    while True:
        run_once(Path(args.out), Path(args.cooldown_file))
        if args.once:
            return 0
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
