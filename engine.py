#!/usr/bin/env python3
"""btc-reactive-hub: Deterministic 28-Box Reactive Architecture & 3-Step Synthesis Compiler.

Pure Python 3.11+ standard library. Read-only consumer of the 5 published upstream
GitHub Pages JSON feeds — zero exchange API polling, zero circularity, zero fabricated
scores, and zero silent synthetic fills. All timestamps pinned to UTC and SGT (UTC+8).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from tide_memory import due_events as _due_tide_events

UTC = dt.timezone.utc
SGT = dt.timezone(dt.timedelta(hours=8), name="SGT")
USER_AGENT = "btc-reactive-hub/1.0 (+read-only-synthesis)"
HTTP_TIMEOUT_S = 18

SOURCES: dict[str, dict[str, str]] = {
    "nav": {
        "name": "BTC-AI-Navigator",
        "metrics_url": "https://aikeluargalee-tech.github.io/BTC-AI-Navigator/metrics.json",
        "dashboard_url": "https://aikeluargalee-tech.github.io/BTC-AI-Navigator/",
    },
    "gate": {
        "name": "BTC-GATE-Protocol v1.2",
        "pack_url": "https://aikeluargalee-tech.github.io/BTC-GATE-Protocol/pack.json",
        "metrics_url": "https://aikeluargalee-tech.github.io/BTC-GATE-Protocol/metrics.json",
        "dashboard_url": "https://aikeluargalee-tech.github.io/BTC-GATE-Protocol/",
    },
    "news": {
        "name": "btc-news-radar",
        "latest_url": "https://aikeluargalee-tech.github.io/btc-news-radar/data/latest_news.json",
        "status_url": "https://aikeluargalee-tech.github.io/btc-news-radar/data/collector_status.json",
        "dashboard_url": "https://aikeluargalee-tech.github.io/btc-news-radar/",
    },
    "macro": {
        "name": "btc-macro-shock-matrix",
        "event_url": "https://aikeluargalee-tech.github.io/btc-macro-shock-matrix/data/macro_shock_event.json",
        "dashboard_url": "https://aikeluargalee-tech.github.io/btc-macro-shock-matrix/",
    },
    "coinglass": {
        "name": "btc-coinglass-snapshot",
        "latest_url": "https://aikeluargalee-tech.github.io/btc-coinglass-snapshot/data/latest.json",
        "dashboard_url": "https://aikeluargalee-tech.github.io/btc-coinglass-snapshot/",
    },
}

SOURCE_LANE_MAP: dict[str, tuple[str, str]] = {
    # Tide (T01-T09)
    "fed_all_releases": ("TIDE", "T01"),
    "fed_monetary_policy": ("TIDE", "T01"),
    "bls_latest_numbers": ("TIDE", "T01"),
    "gn_macro_fed": ("TIDE", "T01"),
    "gn_geopolitical_financial": ("TIDE", "T02"),
    "gn_btc_etf_institutional": ("TIDE", "T05"),
    "sec_press_releases": ("TIDE", "T06"),
    "cftc_press_releases": ("TIDE", "T06"),
    "cftc_enforcement": ("TIDE", "T06"),
    "gn_crypto_regulation": ("TIDE", "T06"),
    "eia_today": ("TIDE", "T08"),
    "eia_press": ("TIDE", "T08"),
    "coindesk_all": ("TIDE", "T09"),
    "theblock_all": ("TIDE", "T09"),
    "gn_btc_breaking": ("TIDE", "T09"),
    # Lightning (L10-L16)
    "coinbase_status": ("LIGHTNING", "L10"),
    "kraken_status": ("LIGHTNING", "L10"),
    "gn_crypto_exchange_risk": ("LIGHTNING", "L10"),
    "ledger_status": ("LIGHTNING", "L11"),
    "trezor_blog": ("LIGHTNING", "L11"),
    "cisa_advisories": ("LIGHTNING", "L11"),
    "nist_news": ("LIGHTNING", "L12"),
    "gn_btc_protocol_quantum": ("LIGHTNING", "L12"),
    "bitcoin_core_releases": ("LIGHTNING", "L13"),
    "bitcoin_github_releases": ("LIGHTNING", "L13"),
    "bitcoin_optech": ("LIGHTNING", "L13"),
    "doj_press": ("LIGHTNING", "L14"),
    "gn_btc_treasury_forced_selling": ("LIGHTNING", "L14"),
    "gn_stablecoin_liquidity": ("LIGHTNING", "L15"),
    "cloudflare_status": ("LIGHTNING", "L16"),
    "aws_health_status": ("LIGHTNING", "L16"),
    "gcp_status": ("LIGHTNING", "L16"),
}

INSOLVENCY_TERMS = (
    "insolvency",
    "bankruptcy",
    "withdrawals halted",
    "withdrawals suspended",
    "chapter 11",
    "frozen withdrawals",
    "hot wallet drained",
    "exchange hack",
)
DEPEG_TERMS = (
    "depeg",
    "redemption halted",
    "redemptions suspended",
    "mass blacklist",
    "reserve shortfall",
    "bank run",
)
CRITICAL_PROTOCOL_TERMS = (
    "consensus bug",
    "chain split",
    "critical vulnerability",
    "emergency release",
    "cve-",
)
CORE_PLATFORM_TERMS = (
    "bitcoin",
    "btc",
    "usdt",
    "usdc",
    "withdrawal",
    "withdrawals",
    "deposit",
    "deposits",
    "outage",
    "degraded",
    "api",
    "trading halt",
    "login",
    "custody",
    "security",
    "vulnerability",
    "breach",
    "hack",
    "exploit",
    "insolvency",
    "bankruptcy",
    "release",
)
MAINTENANCE_TERMS = (
    "scheduled maintenance",
    "upcoming migration",
    "maintenance window",
    "planned maintenance",
)
NOISE_T09_TERMS = (
    "crypto prediction market",
    "polymarket",
    "kalshi",
    "price prediction",
)


def fmt_utc(ts: float | int | None) -> str | None:
    if ts is None or not _is_num(ts):
        return None
    return dt.datetime.fromtimestamp(float(ts), tz=UTC).strftime("%Y-%m-%d %H:%M UTC")


def fmt_sgt(ts: float | int | None) -> str | None:
    if ts is None or not _is_num(ts):
        return None
    return dt.datetime.fromtimestamp(float(ts), tz=SGT).strftime("%Y-%m-%d %H:%M SGT")


def fmt_iso_utc(ts: float | int | None) -> str | None:
    if ts is None or not _is_num(ts):
        return None
    return dt.datetime.fromtimestamp(float(ts), tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_num(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))


def _num(v: Any) -> float | None:
    return float(v) if _is_num(v) else None


def _get(obj: Any, *keys: str) -> Any:
    cur = obj
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _parse_iso(val: Any) -> float | None:
    if not isinstance(val, str) or not val.strip():
        return None
    s = val.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        return None
    return d.astimezone(UTC).timestamp()


def _age_h(ts: float | None, now_ts: float) -> float | None:
    return round((now_ts - ts) / 3600.0, 2) if ts is not None else None


def _fmt_usd_compact(v: float | None, signed: bool = False) -> str:
    if v is None:
        return "N/A"
    sign = ("+" if v > 0 else "-" if v < 0 else "") if signed else ("-" if v < 0 else "")
    av = abs(v)
    if av >= 1e9:
        return f"{sign}${av / 1e9:.2f}B"
    if av >= 1e6:
        return f"{sign}${av / 1e6:.1f}M"
    return f"{sign}${av:,.0f}"


def fetch_json(url: str) -> tuple[dict[str, Any] | None, str | None]:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(
        f"{url}{sep}_cb={int(dt.datetime.now(UTC).timestamp())}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Cache-Control": "no-cache"},
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as r:
            if getattr(r, "status", 200) != 200:
                return None, f"HTTP {r.status}"
            data = json.loads(r.read().decode("utf-8-sig"))
            return (data, None) if isinstance(data, dict) else (None, "Non-object JSON")
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def load_tide_memory(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                events.append(obj)
        except json.JSONDecodeError:
            continue
    return events


def _classify_news(
    news_latest: dict[str, Any] | None,
    now_ts: float,
    lookback_h: float = 72.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Split News Radar items into (active_tide, active_lightning, scheduled_maintenance)."""
    if not news_latest:
        return [], [], []
    active_tide: list[dict[str, Any]] = []
    active_lightning: list[dict[str, Any]] = []
    scheduled: list[dict[str, Any]] = []
    cutoff = now_ts - lookback_h * 3600.0
    for it in news_latest.get("items") or []:
        if not isinstance(it, dict):
            continue
        src = it.get("source") if isinstance(it.get("source"), dict) else {}
        sid = str(src.get("source_id") or "")
        tier = str(src.get("tier") or "T3")
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        title_l = title.lower()
        pub_ts = _parse_iso(it.get("published_at_utc"))
        seen_ts = _parse_iso(it.get("first_seen_at_utc"))
        eff_ts = pub_ts or seen_ts

        # Future-dated or explicit planned maintenance items never fire Lightning alarms
        if (pub_ts is not None and pub_ts > now_ts + 300.0) or any(t in title_l for t in MAINTENANCE_TERMS):
            scheduled.append({
                "source_id": sid,
                "tier": tier,
                "title": title[:160],
                "published_utc": fmt_utc(pub_ts),
                "published_sgt": fmt_sgt(pub_ts),
                "url": it.get("canonical_url") or it.get("original_url"),
            })
            continue

        if eff_ts is not None and eff_ts < cutoff:
            continue
        if it.get("is_commentary_like") is True and tier != "T1":
            continue
        if tier != "T1" and any(nt in title_l for nt in NOISE_T09_TERMS):
            continue

        stream, lane = SOURCE_LANE_MAP.get(sid, ("TIDE", "T09"))
        rec = {
            "item_id": it.get("item_id"),
            "cluster_key": it.get("related_cluster_id") or f"{lane}:{dt.datetime.fromtimestamp(eff_ts or now_ts, tz=UTC).strftime('%Y-%m-%d')}",
            "stream": stream,
            "lane": lane,
            "source_id": sid,
            "source_name": src.get("name") or sid,
            "source_tier": tier,
            "title": title[:180],
            "url": it.get("canonical_url") or it.get("original_url"),
            "pub_ts": eff_ts,
            "pub_utc": fmt_utc(eff_ts),
            "pub_sgt": fmt_sgt(eff_ts),
            "is_commentary": bool(it.get("is_commentary_like")),
        }
        if stream == "LIGHTNING":
            active_lightning.append(rec)
        else:
            active_tide.append(rec)
    return active_tide, active_lightning, scheduled


def _cluster_items(items: list[dict[str, Any]], stream: str) -> list[dict[str, Any]]:
    """Step 1 deterministic clustering: group echoes by cluster_key + lane, count unique sources."""
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for it in items:
        buckets.setdefault((it["lane"], it["cluster_key"]), []).append(it)

    tier_rank = {"T1": 3, "T2": 2, "T3": 1}
    clusters: list[dict[str, Any]] = []
    for (lane, ckey), grp in sorted(buckets.items(), key=lambda kv: max((x["pub_ts"] or 0.0) for x in kv[1]), reverse=True):
        grp_sorted = sorted(grp, key=lambda x: (-tier_rank.get(x["source_tier"], 0), -(x["pub_ts"] or 0.0)))
        lead = grp_sorted[0]
        uniq_sources = sorted({x["source_id"] for x in grp if x["source_id"]})
        urls = list(dict.fromkeys(x["url"] for x in grp_sorted if x.get("url")))[:4]
        earliest_ts = min((x["pub_ts"] for x in grp if x["pub_ts"] is not None), default=None)
        best_tier = "PRIMARY" if lead["source_tier"] == "T1" else ("FORENSIC_SECONDARY" if lead["source_tier"] == "T2" else "UNVERIFIED")
        clusters.append({
            "cluster_id": f"{stream[:1]}-{lane}-{abs(hash((lane, ckey))) % 10000:04d}",
            "stream": stream,
            "lanes": [lane],
            "root_driver": lead["title"],
            "news_type": "HARD_ACT" if (best_tier == "PRIMARY" and not lead["is_commentary"]) else ("HARD_THREAT" if best_tier == "FORENSIC_SECONDARY" else "SOFT_CHATTER"),
            "source_tier": best_tier,
            "independent_sources_n": len(uniq_sources),
            "sources": uniq_sources,
            "item_count": len(grp),
            "earliest_pub_ts": earliest_ts,
            "earliest_pub_utc": fmt_utc(earliest_ts),
            "earliest_pub_sgt": fmt_sgt(earliest_ts),
            "primary_urls": urls,
            "what_was_not_said": "Deterministic RSS clustering only — LLM verification disabled ($0 mode).",
        })
    return clusters


def _call_gemini_verifier(
    cluster: dict[str, Any],
    endogenous_refs: dict[str, Any],
    api_key: str,
    model: str = "gemini-2.5-flash",
) -> dict[str, Any] | None:
    """Optional grounded Step 2 verifier (strictly off without --use-gemini + GEMINI_API_KEY)."""
    prompt = (
        "You are Step 2 (Devil's Advocate) for BTC spot swing monitoring. "
        "Audit the headline below against public primary sources using Google Search. "
        "Return ONLY JSON with keys: priced_in_score (-1|0|1), what_was_not_said (short string), counter_thesis (1 sentence).\n"
        f"CLUSTER: {json.dumps({'lane': cluster['lanes'], 'title': cluster['root_driver'], 'urls': cluster['primary_urls']})}\n"
        f"ENDOGENOUS_REFS: {json.dumps(endogenous_refs)}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 350},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read().decode("utf-8"))
        parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
        txt = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and "text" in p)
        m = re.search(r"\{.*\}", txt, re.S)
        if not m:
            return None
        obj = json.loads(m.group(0))
        if obj.get("priced_in_score") not in (-1, 0, 1):
            return None
        return obj
    except Exception:
        return None


def _step2_devils_advocate(
    cluster: dict[str, Any],
    endogenous_ok: bool,
    nav: dict[str, Any] | None,
    cg: dict[str, Any] | None,
    macro_ev: dict[str, Any] | None,
    now_ts: float,
    *,
    is_core_lightning: bool = False,
) -> dict[str, Any]:
    """Step 2 lane-aware fail-closed priced-in check. Returns priced_in_score=None if stale/missing."""
    latency_min = (
        round(max(0.0, (now_ts - cluster["earliest_pub_ts"]) / 60.0), 1)
        if cluster.get("earliest_pub_ts") is not None
        else None
    )
    if not endogenous_ok or nav is None:
        return {
            "priced_in_score": None,
            "exhaustion_flag": None,
            "latency_min": latency_min,
            "counter_thesis": "DEGRADED — endogenous positioning unavailable or stale (>2h); refusing to default priced_in_score to 0.",
            "missing_evidence": ["fresh_nav_endogenous_ctx"],
            "endogenous_refs": {},
        }

    okx_fp = _num(_get(nav, "derivs", "okx_funding_percentile_90d"))
    oi_mcap = _num(_get(nav, "derivs", "coinglass_btc_global", "oi_mcap_pctl"))
    dvol_p = _num(_get(nav, "derivs", "options", "dvol_percentile"))
    liq_24h = _num(_get(nav, "derivs", "coinglass_btc_global", "btc_liq_total_24h_usd"))
    spot_chg_24h = _num(_get(cg, "snapshot", "price_chg_24h"))
    fng = _num(_get(nav, "macro", "fear_greed", "value"))
    macro_state = str((macro_ev or {}).get("alert_state") or "UNKNOWN")

    exhaustion = bool((liq_24h is not None and liq_24h >= 300_000_000.0) or (fng is not None and fng <= 15))
    crowded_high = bool((okx_fp is not None and okx_fp >= 85.0) or (oi_mcap is not None and oi_mcap >= 90.0))
    big_move = bool(spot_chg_24h is not None and abs(spot_chg_24h) >= 4.0)
    macro_active = macro_state in ("RED_CONFIRMED_RISK_OFF", "TEAL_CONFIRMED_RISK_ON")

    # Lane-aware logic: never mark routine RSS headlines +1 just because F&G is low!
    if macro_active:
        if exhaustion and big_move:
            score = 1
            thesis = f"Macro shock ({macro_state}) coincided with {spot_chg_24h:+.1f}% move and washout metrics (partial pricing-in)."
        else:
            score = -1
            thesis = f"Macro shock confirmed ({macro_state}) without completed leverage washout."
    elif is_core_lightning and cluster["stream"] == "LIGHTNING" and cluster["source_tier"] == "PRIMARY":
        if (latency_min is not None and latency_min <= 30.0) or crowded_high:
            score = -1
            thesis = "Fresh T1 core Lightning event against elevated OI/funding positioning — treat as unpriced until confirmed."
        else:
            score = 0
            thesis = "T1 Lightning event older than 30m without extreme liquidation washout; verify primary wording manually."
    elif big_move and exhaustion and cluster["stream"] == "TIDE" and cluster["lanes"][0] in ("T01", "T02", "T03", "T04"):
        score = 1
        thesis = f"Macro lane coincides with {spot_chg_24h:+.1f}% 24h move and extreme fear/liq washout."
    else:
        score = 0
        thesis = "Routine headline during GREEN_NOISE macro backdrop — no cross-asset surprise proven."

    missing = []
    if cg is None:
        missing.append("coinglass_lane")
    if okx_fp is None:
        missing.append("okx_funding_percentile_90d")

    return {
        "priced_in_score": score,
        "exhaustion_flag": exhaustion,
        "latency_min": latency_min,
        "counter_thesis": thesis,
        "missing_evidence": missing,
        "endogenous_refs": {
            "okx_funding_pctl_90d": okx_fp,
            "oi_mcap_pctl": oi_mcap,
            "dvol_pctl_251d": dvol_p,
            "liq_24h_total_usd": liq_24h,
            "fear_greed": fng,
            "price_chg_24h_pct": spot_chg_24h,
        },
    }


def _evaluate_gate(gate_pack: dict[str, Any] | None, gate_metrics: dict[str, Any] | None, now_ts: float) -> dict[str, Any]:
    if not gate_pack:
        return {"status": "OFFLINE", "verdict": None, "torn": False, "age_h": None}
    torn = False
    if gate_metrics:
        pno = gate_pack.get("report_number")
        mno = gate_metrics.get("pack_no")
        pe = gate_pack.get("evaluated_utc")
        me = gate_metrics.get("evaluated_utc")
        if (pno is not None and mno is not None and int(pno) != int(mno)) or (pe and me and pe != me):
            torn = True
    built_ts = _num((gate_metrics or {}).get("built_ts")) or _parse_iso(gate_pack.get("evaluated_utc"))
    age = _age_h(built_ts, now_ts)
    if torn:
        return {"status": "OFFLINE", "verdict": gate_pack.get("verdict"), "torn": True, "age_h": age, "built_ts": built_ts}
    st = "STALE" if (age is None or age > 28.0) else "OK"
    return {
        "status": st,
        "verdict": str(gate_pack.get("verdict") or "UNKNOWN").upper(),
        "torn": False,
        "age_h": age,
        "built_ts": built_ts,
        "layer_g": _get(gate_pack, "layer_g", "status"),
        "layer_a": _get(gate_pack, "layer_a", "band_status"),
        "layer_t": _get(gate_pack, "layer_t", "state"),
        "layer_e": _get(gate_pack, "layer_e", "state"),
        "support": _get(gate_pack, "anchors", "support", "price"),
        "resistance": _get(gate_pack, "anchors", "resistance", "price"),
        "invalidation": _get(gate_pack, "anchors", "invalidation", "price"),
    }


def compile_state(
    *,
    nav: dict[str, Any] | None,
    gate_pack: dict[str, Any] | None,
    gate_metrics: dict[str, Any] | None,
    news_latest: dict[str, Any] | None,
    news_status: dict[str, Any] | None,
    macro_ev: dict[str, Any] | None,
    cg_latest: dict[str, Any] | None,
    tide_memory: list[dict[str, Any]] | None = None,
    errors: dict[str, str] | None = None,
    now_ts: float | None = None,
    use_gemini: bool = False,
    gemini_api_key: str = "",
    pack_no: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build (reactive_state, synthesis_verdict_v1) purely deterministically."""
    ts = float(now_ts if now_ts is not None else dt.datetime.now(UTC).timestamp())
    errs = errors or {}
    mem = tide_memory or []

    nav_ts = _num((nav or {}).get("built_ts"))
    nav_age_h = _age_h(nav_ts, ts)
    nav_status = "OFFLINE" if nav is None else ("STALE" if (nav_age_h is None or nav_age_h > 2.0) else ("PARTIAL" if nav.get("complete") is False else "OK"))

    gate_eval = _evaluate_gate(gate_pack, gate_metrics, ts)

    news_ts = _parse_iso((news_status or {}).get("last_successful_cycle_at_utc") or (news_latest or {}).get("generated_at_utc"))
    news_age_min = round(max(0.0, (ts - news_ts) / 60.0), 1) if news_ts is not None else None
    news_overall = str((news_status or {}).get("overall_status") or ("OFFLINE" if news_latest is None else "UNKNOWN")).upper()

    macro_ts = _parse_iso((macro_ev or {}).get("timestamp_utc"))
    macro_age_min = round(max(0.0, (ts - macro_ts) / 60.0), 1) if macro_ts is not None else None
    macro_state = str((macro_ev or {}).get("alert_state") or "OFFLINE").upper()

    cg_ts = _parse_iso((cg_latest or {}).get("generated"))
    cg_age_h = _age_h(cg_ts, ts)
    cg_status = "OFFLINE" if cg_latest is None else ("STALE" if (cg_age_h is None or cg_age_h > 8.0) else "OK")

    endogenous_ok = (nav is not None) and (nav_age_h is not None and nav_age_h <= 2.0) and (gate_eval["status"] != "OFFLINE")

    # Step 1: Hard-partitioned Tide vs Lightning clustering (future maintenance stripped)
    tide_items, lightning_items, scheduled_items = _classify_news(news_latest, ts, lookback_h=72.0)
    lightning_clusters = _cluster_items(lightning_items, "LIGHTNING")
    tide_clusters = _cluster_items(tide_items, "TIDE")
    all_clusters = (lightning_clusters + tide_clusters)[:20]

    # Step 2 + Step 3: Per-cluster Devil's Advocate & deterministic Reaction/Veto
    active_veto_codes: list[str] = []
    grad_candidates: list[dict[str, Any]] = []
    tip_canary = _get(nav, "network", "tip_canary") or {}
    tip_split = tip_canary.get("split_alert") is True
    shock_active = bool(_get(nav, "macro", "catalyst_schedule", "shock_flag", "active"))

    if gate_eval["status"] == "OFFLINE":
        active_veto_codes.append("VETO_DATA_FAIL_CLOSED")
    if tip_split:
        active_veto_codes.append("VETO_PROTOCOL_OR_CHAIN_SPLIT")
    if shock_active:
        active_veto_codes.append("VETO_NAV_SHOCK_FLAG")

    gemini_calls = 0
    gemini_enabled = bool(use_gemini and gemini_api_key.strip())
    for cl in all_clusters:
        txt_l = cl["root_driver"].lower()
        is_core_lgt = (
            cl["stream"] == "LIGHTNING"
            and cl["source_tier"] == "PRIMARY"
            and any(k in txt_l for k in CORE_PLATFORM_TERMS + INSOLVENCY_TERMS + DEPEG_TERMS + CRITICAL_PROTOCOL_TERMS)
        )
        da = _step2_devils_advocate(cl, endogenous_ok, nav, cg_latest, macro_ev, ts, is_core_lightning=is_core_lgt)
        if gemini_enabled and is_core_lgt and gemini_calls < 2 and endogenous_ok:
            g_res = _call_gemini_verifier(cl, da["endogenous_refs"], gemini_api_key.strip())
            gemini_calls += 1
            if g_res:
                da["priced_in_score"] = int(g_res["priced_in_score"])
                if g_res.get("counter_thesis"):
                    da["counter_thesis"] = f"[Gemini Grounded] {str(g_res['counter_thesis'])[:220]}"
                if g_res.get("what_was_not_said"):
                    cl["what_was_not_said"] = str(g_res["what_was_not_said"])[:240]
        cl["devils_advocate"] = da
        vcodes: list[str] = []
        rule = "DEFAULT_AMBIENT"
        band = "AMBIENT"

        if cl["stream"] == "LIGHTNING" and cl["source_tier"] == "PRIMARY":
            if cl["lanes"][0] == "L10" and any(k in txt_l for k in INSOLVENCY_TERMS):
                vcodes.append("VETO_EXCHANGE_INSOLVENCY")
                band, rule = "HARD_VETO", "L10_PRIMARY_INSOLVENCY_KEYWORD"
            elif cl["lanes"][0] == "L15" and any(k in txt_l for k in DEPEG_TERMS):
                vcodes.append("VETO_USDT_RAIL_STRESS")
                band, rule = "HARD_VETO", "L15_PRIMARY_DEPEG_KEYWORD"
            elif cl["lanes"][0] == "L13" and any(k in txt_l for k in CRITICAL_PROTOCOL_TERMS):
                vcodes.append("VETO_PROTOCOL_OR_CHAIN_SPLIT")
                band, rule = "HARD_VETO", "L13_PRIMARY_PROTOCOL_KEYWORD"
            elif any(k in txt_l for k in CORE_PLATFORM_TERMS):
                band, rule = "WIND", "LIGHTNING_T1_EVENT_REVIEW"
            else:
                band, rule = "AMBIENT", "T1_NON_CORE_OR_ALTCOIN_ITEM"
            # Candidate for 4-gate Lightning -> Tide graduation review (never auto-persisted)
            if cl["news_type"] == "HARD_ACT" and band != "AMBIENT":
                grad_candidates.append({
                    "cluster_id": cl["cluster_id"],
                    "origin_lane": cl["lanes"][0],
                    "headline": cl["root_driver"],
                    "source_tier": cl["source_tier"],
                    "earliest_pub_utc": cl["earliest_pub_utc"],
                    "earliest_pub_sgt": cl["earliest_pub_sgt"],
                    "gates": {
                        "verification": "PASS (T1 HARD_ACT)",
                        "persistence_72h": "PENDING_REVIEW",
                        "materiality_10k_btc_or_0_05pct": "PENDING_HUMAN_CHECK",
                        "anti_flap_2x_6h": "PENDING_OBSERVATION",
                    },
                    "url": cl["primary_urls"][0] if cl["primary_urls"] else None,
                })
        elif macro_state in ("AMBER_WATCH", "RED_CONFIRMED_RISK_OFF", "TEAL_CONFIRMED_RISK_ON") and cl["stream"] == "TIDE":
            band, rule = "WIND", f"MACRO_MATRIX_{macro_state}"

        for vc in vcodes:
            if vc not in active_veto_codes:
                active_veto_codes.append(vc)
        cl["reaction"] = {"band": band, "veto_codes": vcodes, "rule_triggered": rule}

    # Global Effective Band (strict precedence)
    if active_veto_codes:
        effective_band = "HARD_VETO"
    elif (
        macro_state in ("AMBER_WATCH", "RED_CONFIRMED_RISK_OFF", "TEAL_CONFIRMED_RISK_ON")
        or gate_eval["verdict"] in ("WATCH", "PROTECTIVE_TRIM")
        or any(c["reaction"]["band"] == "WIND" for c in all_clusters)
    ):
        effective_band = "WIND"
    else:
        effective_band = "AMBIENT"

    confidence_status = (
        "DEGRADED_UNAVAILABLE"
        if (not endogenous_ok or news_latest is None)
        else ("PARTIAL" if (nav_status != "OK" or cg_status != "OK" or macro_state == "DEGRADED_DATA_UNAVAILABLE" or news_overall == "DEGRADED") else "OK")
    )

    missing_inputs = [k for k, v in (("nav", nav), ("gate", gate_pack), ("news", news_latest), ("macro", macro_ev), ("coinglass", cg_latest)) if v is None]
    if gate_eval["torn"]:
        missing_inputs.append("gate_torn_read")

    verdict_doc = {
        "schema_version": "1.0",
        "pack_no": int(pack_no) if pack_no is not None else None,
        "verdict_id": f"SYN-{dt.datetime.fromtimestamp(ts, tz=UTC).strftime('%Y-%m-%dT%H%MZ')}",
        "llm_adapter": f"GEMINI_GROUNDED ({gemini_calls} calls)" if gemini_calls > 0 else ("GEMINI_ARMED_IDLE" if gemini_enabled else "DISABLED_DETERMINISTIC"),
        "evaluated_utc": fmt_iso_utc(ts),
        "evaluated_sgt": fmt_sgt(ts),
        "expires_utc": fmt_iso_utc(ts + 4 * 3600),
        "expires_sgt": fmt_sgt(ts + 4 * 3600),
        "confidence_status": confidence_status,
        "input_health": {
            "tide_age_h": nav_age_h,
            "lightning_age_min": news_age_min,
            "endogenous_age_h": nav_age_h,
            "gate_status": gate_eval["status"],
            "macro_matrix_state": macro_state,
            "coinglass_status": cg_status,
            "missing_inputs": missing_inputs,
        },
        "clusters": all_clusters[:12],
        "effective_band": effective_band,
        "active_veto_codes": active_veto_codes,
        "handoff_to_gate": {
            "advisory_only": True,
            "suggest_layer_g_shock": "VETO_NAV_SHOCK_FLAG" in active_veto_codes or macro_state == "RED_CONFIRMED_RISK_OFF",
            "veto_btc_to_usdt_rotation": "VETO_USDT_RAIL_STRESS" in active_veto_codes,
            "block_exchange_deposits": "VETO_EXCHANGE_INSOLVENCY" in active_veto_codes,
            "freeze_onchain_actions": "VETO_PROTOCOL_OR_CHAIN_SPLIT" in active_veto_codes,
        },
    }

    # Build 28-box live snapshot (9 Tide + 7 Lightning + 12 Endogenous)
    boxes = _build_28_boxes(nav, gate_eval, news_latest, news_status, macro_ev, cg_latest, tide_items, lightning_items, scheduled_items)

    counts = {"LIVE": 0, "PARTIAL": 0, "GAP": 0, "SKIP": 0}
    for b in boxes:
        counts[b["status"]] = counts.get(b["status"], 0) + 1

    state_doc = {
        "schema_version": "1.0",
        "app": "btc-reactive-hub",
        "pack_no": int(pack_no) if pack_no is not None else None,
        "built_ts": round(ts, 0),
        "built_utc": fmt_utc(ts),
        "built_sgt": fmt_sgt(ts),
        "built_iso_utc": fmt_iso_utc(ts),
        "sources": SOURCES,
        "source_health": {
            "nav": {"status": nav_status, "age_h": nav_age_h, "error": errs.get("nav")},
            "gate": {"status": gate_eval["status"], "age_h": gate_eval["age_h"], "torn": gate_eval["torn"], "error": errs.get("gate")},
            "news": {"status": news_overall, "age_min": news_age_min, "healthy": (news_status or {}).get("healthy_sources_count"), "failed": (news_status or {}).get("failed_sources_count"), "error": errs.get("news")},
            "macro": {"status": macro_state, "age_min": macro_age_min, "score": (macro_ev or {}).get("composite_score"), "tradfi_open": (macro_ev or {}).get("tradfi_session_open"), "error": errs.get("macro")},
            "coinglass": {"status": cg_status, "age_h": cg_age_h, "batch": (cg_latest or {}).get("batch"), "error": errs.get("coinglass")},
        },
        "box_counts": counts,
        "verdict": verdict_doc,
        "gate_summary": gate_eval,
        "graduation": {
            "memory_active_count": sum(1 for e in mem if e.get("status") == "ACTIVE_STRUCTURAL"),
            "memory_review_due_count": len(_due_tide_events(mem, ts)),
            "memory_events": mem[-10:],
            "candidates": grad_candidates[:8],
            "scheduled_maintenance_filtered": len(scheduled_items),
            "scheduled_samples": scheduled_items[:6],
        },
        "boxes": boxes,
    }
    return state_doc, verdict_doc


def _count_lane(items: list[dict[str, Any]], lane: str) -> int:
    return sum(1 for x in items if x["lane"] == lane)


def _build_28_boxes(
    nav: dict[str, Any] | None,
    gate_eval: dict[str, Any],
    news_latest: dict[str, Any] | None,
    news_status: dict[str, Any] | None,
    macro_ev: dict[str, Any] | None,
    cg_latest: dict[str, Any] | None,
    tide_items: list[dict[str, Any]],
    lightning_items: list[dict[str, Any]],
    scheduled_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    real10y = _num(_get(nav, "macro", "real10y", "value"))
    us10y = _num(_get(nav, "macro", "us10y", "value"))
    net_liq_b = _num(_get(nav, "macro", "liquidity_and_credit", "net_liquidity_usd_b"))
    ecb_dfr = _num(_get(nav, "macro", "liquidity_and_credit", "ecb_dfr_pct"))
    hy_oas = _num(_get(nav, "macro", "liquidity_and_credit", "hy_oas_pct"))
    dxy = _num(_get(nav, "macro", "dxy", "value"))
    vix = _num(_get(nav, "macro", "vix", "value"))
    spx = _num(_get(nav, "macro", "spx", "value"))
    corr = _num(_get(nav, "macro", "btc_spx_corr", "value"))
    gz = _num(_get(nav, "macro", "btc_gold_z52"))
    etf1 = _num(_get(nav, "flows", "us_spot_etf_netflow_usd", "1d"))
    etf20 = _num(_get(nav, "flows", "us_spot_etf_netflow_usd", "20d"))
    st_sup = _num(_get(nav, "flows", "stablecoin_pegged_usd", "supply_usd"))
    st_7d = _num(_get(nav, "flows", "stablecoin_pegged_usd", "change_7d_pct"))
    fng = _num(_get(nav, "macro", "fear_greed", "value"))
    fng_cls = _get(nav, "macro", "fear_greed", "classification")
    ms_state = (macro_ev or {}).get("alert_state") or "OFFLINE"

    oi_glob = _num(_get(nav, "derivs", "coinglass_btc_global", "global_oi_usd"))
    oi_pctl = _num(_get(nav, "derivs", "coinglass_btc_global", "oi_mcap_pctl"))
    liq24 = _num(_get(nav, "derivs", "coinglass_btc_global", "btc_liq_total_24h_usd"))
    imb1 = _num(_get(nav, "spot_flow", "l2_order_book", "bands", "1.0", "imb_pct"))
    poc = _num(_get(nav, "structure", "volume_profile", "poc"))
    cvd24 = _num(_get(nav, "spot_flow", "spot_cvd_btc", "24h"))
    pcvd7 = _num(_get(nav, "derivs", "perp_cvd_btc", "7d"))
    dvol = _num(_get(nav, "derivs", "options", "dvol"))
    dvol_p = _num(_get(nav, "derivs", "options", "dvol_percentile"))
    pc_rat = _num(_get(nav, "derivs", "options", "put_call_oi_ratio"))
    mpain = _num(_get(nav, "derivs", "options", "max_pain_usd"))
    okx_fr = _num(_get(nav, "derivs", "funding_8h_pct", "okx"))
    okx_basis = _num(_get(nav, "derivs", "basis_pct", "okx"))
    mvrv = _num(_get(nav, "onchain", "mvrv"))
    sopr = _num(_get(nav, "onchain", "sopr"))
    exnet = _num(_get(nav, "onchain", "exchange_netflow"))
    spot = _num(_get(nav, "spot_flow", "live_spot_ref"))
    ema21 = _num(_get(nav, "structure", "d1", "ema21"))
    sma200 = _num(_get(nav, "structure", "d1", "sma200"))
    hr = _num(_get(nav, "network", "mining", "hashrate_eh_s_latest"))
    hr30 = _num(_get(nav, "network", "mining", "hashrate_eh_s_30d_change_pct"))
    diff_est = _num(_get(nav, "network", "mining", "difficulty_est_change_pct"))
    nupl = _num(_get(nav, "onchain", "nupl"))
    sip = _num(_get(nav, "onchain", "supply_in_profit_pct"))
    spread = _num(_get(nav, "spot_flow", "venue_spread_pct"))
    cb_bps = _num(_get(nav, "spot_flow", "coinbase_premium_bps"))
    fee_f = _get(nav, "network", "fees_sat_vb", "fastest")
    mp_tx = _get(nav, "network", "mempool", "tx_count")
    tc_split = _get(nav, "network", "tip_canary", "split_alert")
    tc_h = _get(nav, "network", "tip_canary", "mempool_height")

    def box(bid: str, group: str, title: str, status: str, reading: str, detail: str, owner: str, tag: str | None = None) -> dict[str, Any]:
        return {"id": bid, "group": group, "title": title, "status": status, "reading": reading, "detail": detail, "owner": owner, "tag": tag}

    return [
        # --- TIDE (T01–T09) ---
        box("T01", "TIDE", "Central Banks & Liquidity", "LIVE" if (net_liq_b is not None and ecb_dfr is not None) else "PARTIAL",
            f"10Y {us10y:.2f}% · Real {real10y:.2f}%" if us10y is not None and real10y is not None else "US yields N/A",
            (f"NetLiq ${net_liq_b/1000:.2f}T · ECB {ecb_dfr:.2f}% · {_count_lane(tide_items,'T01')} items" if (net_liq_b is not None and ecb_dfr is not None) else f"{_count_lane(tide_items,'T01')} active items · Fed/BLS RSS · no BOJ/ECB/M2 yet"), "NAV + News + Matrix"),
        box("T02", "TIDE", "Geopolitics & Energy", "PARTIAL",
            f"Matrix: {ms_state}",
            f"{_count_lane(tide_items,'T02')} active items · WTI tiebreaker · no Brent/TTF", "Matrix + News"),
        box("T03", "TIDE", "Sovereign Debt & FX", "PARTIAL",
            f"DXY {dxy:.2f}" if dxy is not None else "DXY N/A",
            f"USDJPY/US10Y in Matrix · no deficit/auction-tail feed", "NAV + GATE + Matrix"),
        box("T04", "TIDE", "Cross-Asset Risk & Credit", "LIVE" if (hy_oas is not None and spx is not None and vix is not None) else "PARTIAL",
            f"SPX {spx:,.0f} · VIX {vix:.1f}" if spx is not None and vix is not None else "Cross-asset N/A",
            (f"HY OAS {hy_oas:.2f}% · 60d corr {corr:+.2f} · Z52 {gz:+.2f}" if (hy_oas is not None and corr is not None and gz is not None) else (f"60d corr {corr:+.2f} · BTC/Gold Z52 {gz:+.2f} · no HY credit OAS" if corr is not None and gz is not None else "No HY credit OAS")), "NAV + Matrix"),
        box("T05", "TIDE", "Institutional & ETF Flows", "PARTIAL",
            f"1D {_fmt_usd_compact(etf1, True)} · 20D {_fmt_usd_compact(etf20, True)}",
            f"{_count_lane(tide_items,'T05')} active items · no AUM/issuer split", "NAV + CG + News"),
        box("T06", "TIDE", "Policy, Tax & Regulation", "PARTIAL",
            f"{_count_lane(tide_items,'T06')} active (72h)",
            "SEC + CFTC press & enf. LIVE · no tax/bill tracker", "News Radar"),
        box("T07", "TIDE", "Fiat Rails & Stablecoins", "LIVE" if st_sup else "PARTIAL",
            f"{_fmt_usd_compact(st_sup)} ({st_7d:+.2f}% 7D)" if st_sup and st_7d is not None else "N/A",
            "DefiLlama peggedUSD + CORTEX S1 peg rails", "NAV + CORTEX"),
        box("T08", "TIDE", "Energy & AI Compute", "GAP",
            "No CI-reachable feed",
            "Parked: EIA RSS HTTP 403 on GH runners; no free grid-tariff/AI-power series", "—"),
        box("T09", "TIDE", "Media & Retail Narrative", "PARTIAL",
            f"F&G {int(fng)}/100 ({fng_cls})" if fng is not None else "F&G N/A",
            f"{_count_lane(tide_items,'T09')} headlines (72h) · no search-trend index", "NAV + News"),

        # --- LIGHTNING (L10–L16) ---
        box("L10", "LIGHTNING", "Exchange & Custodian Breaches", "PARTIAL",
            f"{_count_lane(lightning_items,'L10')} active (72h)",
            "Coinbase/Kraken status + T3 · no Binance/OKX RSS", "News + CORTEX"),
        box("L11", "LIGHTNING", "Wallet & AI-Exploit Security", "PARTIAL",
            f"{_count_lane(lightning_items,'L11')} active (72h)",
            "CISA + Ledger status + Trezor blog LIVE", "News Radar"),
        box("L12", "LIGHTNING", "Cryptography & Quantum", "PARTIAL",
            f"{_count_lane(lightning_items,'L12')} active (72h)",
            "NIST news + T3 quantum · no CSRC/IACR feed", "News + CORTEX"),
        box("L13", "LIGHTNING", "Protocol Core & Consensus", "LIVE" if tc_split is False else ("PARTIAL" if tc_split is None else "PARTIAL"),
            f"Tip #{tc_h} · {'SPLIT!' if tc_split else 'MATCH'}" if tc_h else "Canary N/A",
            f"Core RSS + GH releases + dual-explorer canary", "NAV + News",
            tag="VETO" if tc_split else None),
        box("L14", "LIGHTNING", "Sovereign Seizures & Freezes", "PARTIAL",
            f"{_count_lane(lightning_items,'L14')} active (72h)",
            "US DOJ press RSS + T3 leads · no OFAC/USMS wallet feed", "News Radar"),
        box("L15", "LIGHTNING", "Stablecoin Depegs & Bank Runs", "PARTIAL",
            f"{_count_lane(lightning_items,'L15')} active (72h)",
            "CORTEX S1 peg veto is loopback/Telegram only", "CORTEX + News"),
        box("L16", "LIGHTNING", "Cyber-War & Infrastructure", "PARTIAL",
            f"{_count_lane(lightning_items,'L16')} active (72h)",
            f"Cloudflare/AWS/GCP LIVE ({len(scheduled_items)} maint. filtered)", "News Radar"),

        # --- ENDOGENOUS (E01–E12) ---
        box("E01", "ENDOGENOUS", "Liquidation Cascades & Leverage", "LIVE" if oi_glob else "PARTIAL",
            f"OI {_fmt_usd_compact(oi_glob)} · Liq {_fmt_usd_compact(liq24)}",
            f"OI/MCap {oi_pctl:.0f}th pct · heatmaps ESTIMATED" if oi_pctl is not None else "Heatmaps ESTIMATED",
            "NAV + CG + CORTEX", tag="ESTIMATED"),
        box("E02", "ENDOGENOUS", "Order Book Depth & Magnets", "LIVE" if poc else "PARTIAL",
            f"30D POC ${poc:,.0f}" if poc else "POC N/A",
            f"L2 ±1% imb {imb1:+.1f}% (3 venues)" if imb1 is not None else "Visible L2 resting only", "NAV + SR-Bands"),
        box("E03", "ENDOGENOUS", "Microstructure & Order Flow", "LIVE" if cvd24 is not None else "PARTIAL",
            f"Spot 24H {cvd24:+,.0f} BTC" if cvd24 is not None else "CVD N/A",
            f"Perp 7D {pcvd7:+,.0f} BTC · HFT slippage SKIP" if pcvd7 is not None else "HFT slippage SKIP",
            "NAV + Whale-Flow", tag="SKIP SUB"),
        box("E04", "ENDOGENOUS", "Derivatives, Options & Vol", "LIVE" if dvol is not None else "PARTIAL",
            f"DVOL {dvol:.1f} ({dvol_p:.0f}th pct)" if dvol is not None and dvol_p is not None else "DVOL N/A",
            f"P/C {pc_rat:.3f} · Max Pain ${mpain:,.0f}" if pc_rat is not None and mpain is not None else "Net GEX ESTIMATED",
            "NAV + OFI + CORTEX", tag="ESTIMATED"),
        box("E05", "ENDOGENOUS", "Perp Swaps & Basis Funding", "LIVE" if okx_fr is not None else "PARTIAL",
            f"OKX {okx_fr:+.4f}% / 8h" if okx_fr is not None else "Funding N/A",
            f"Basis {okx_basis:+.3f}% · arb execution SKIP" if okx_basis is not None else "Arb execution SKIP",
            "NAV + CG + CORTEX", tag="SKIP SUB"),
        box("E06", "ENDOGENOUS", "On-Chain Activity & UTXO", "LIVE" if mvrv is not None else "PARTIAL",
            f"MVRV {mvrv:.3f} · SOPR {sopr:.3f}" if mvrv is not None and sopr is not None else (f"MVRV {mvrv:.3f}" if mvrv is not None else "N/A"),
            f"Exch net {exnet:+,.0f} BTC · scrapes may lag" if exnet is not None else "CoinMetrics + Algoros + Kote", "NAV + CG"),
        box("E07", "ENDOGENOUS", "Technical Structure & Levels", "LIVE" if spot and ema21 else "PARTIAL",
            f"${spot:,.0f} · GATE {gate_eval['verdict'] or '?'}" if spot else "N/A",
            f"EMA21 ${ema21:,.0f} · SMA200 ${sma200:,.0f}" if ema21 and sma200 else "Closed UTC bars only", "NAV + GATE"),
        box("E08", "ENDOGENOUS", "Miner Economics & Hash Rate", "LIVE" if hr is not None else "PARTIAL",
            f"{hr:.1f} EH/s ({hr30:+.1f}% 30d)" if hr is not None and hr30 is not None else "Hashrate N/A",
            f"Est retarget {diff_est:+.2f}% · CG 4 miner slugs" if diff_est is not None else "mempool.space + CG", "NAV + CG"),
        box("E09", "ENDOGENOUS", "Stop-Loss & Squeeze Maps", "SKIP",
            "Design SKIP",
            "Private stop books; realized squeezes in CORTEX", "CORTEX (realized)", tag="SKIP"),
        box("E10", "ENDOGENOUS", "Holder Behavior & Realized Value", "PARTIAL",
            f"NUPL {nupl:+.3f} · Profit {sip:.1f}%" if nupl is not None and sip is not None else "NUPL N/A",
            "CG 4 P/L slugs · no free CDD / LTH split", "NAV + CG"),
        box("E11", "ENDOGENOUS", "Exchange Reserves & Arb", "PARTIAL",
            f"CB {cb_bps:+.1f} bps · Sprd {spread:.2f}%" if cb_bps is not None and spread is not None else "Spread N/A",
            "Flows only (no absolute reserve bal.) · arb SKIP", "NAV + OFI", tag="SKIP SUB"),
        box("E12", "ENDOGENOUS", "Mempool & Tx Plumbing", "LIVE" if fee_f is not None else "PARTIAL",
            f"Fees {fee_f} sat/vB · {mp_tx:,d} txs" if fee_f is not None and mp_tx is not None else "Mempool N/A",
            "mempool.space live · Bitcoin L1 MEV SKIP", "NAV (mempool.space)", tag="SKIP SUB"),
    ]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Compile deterministic BTC Reactive Architecture Hub state.")
    p.add_argument("--out-dir", default="data", help="Output directory (default: data)")
    p.add_argument("--memory-file", default="data/tide_memory_events.jsonl", help="Append-only Tide memory JSONL")
    p.add_argument("--use-gemini", action="store_true", help="Enable optional grounded Gemini Step 2 verifier (capped 2 calls/run)")
    args = p.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mem_path = Path(args.memory_file)
    if not mem_path.exists():
        mem_path.parent.mkdir(parents=True, exist_ok=True)
        mem_path.write_text("", encoding="utf-8")

    errors: dict[str, str] = {}
    nav, err = fetch_json(SOURCES["nav"]["metrics_url"])
    if err:
        errors["nav"] = err
    gp, err = fetch_json(SOURCES["gate"]["pack_url"])
    if err:
        errors["gate"] = err
    gm, gm_err = fetch_json(SOURCES["gate"]["metrics_url"])
    if gm_err and "gate" not in errors:
        errors["gate"] = gm_err
    nl, err = fetch_json(SOURCES["news"]["latest_url"])
    if err:
        errors["news"] = err
    ns, ns_err = fetch_json(SOURCES["news"]["status_url"])
    if ns_err and "news" not in errors:
        errors["news"] = ns_err
    ms, err = fetch_json(SOURCES["macro"]["event_url"])
    if err:
        errors["macro"] = err
    cg, err = fetch_json(SOURCES["coinglass"]["latest_url"])
    if err:
        errors["coinglass"] = err

    prev_pack_no = 0
    prev_state_path = out_dir / "reactive_state.json"
    if prev_state_path.exists():
        try:
            prev_doc = json.loads(prev_state_path.read_text(encoding="utf-8"))
            if isinstance(prev_doc, dict) and isinstance(prev_doc.get("pack_no"), int) and not isinstance(prev_doc.get("pack_no"), bool):
                prev_pack_no = prev_doc["pack_no"]
        except (OSError, json.JSONDecodeError):
            prev_pack_no = 0
    next_pack_no = prev_pack_no + 1

    mem = load_tide_memory(mem_path)
    state_doc, verdict_doc = compile_state(
        nav=nav,
        gate_pack=gp,
        gate_metrics=gm,
        news_latest=nl,
        news_status=ns,
        macro_ev=ms,
        cg_latest=cg,
        tide_memory=mem,
        errors=errors,
        use_gemini=args.use_gemini,
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        pack_no=next_pack_no,
    )
    (out_dir / "reactive_state.json").write_text(json.dumps(state_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "synthesis_verdict.json").write_text(json.dumps(verdict_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Built btc-reactive-hub Pack #{next_pack_no} | {state_doc['built_utc']} / {state_doc['built_sgt']} | "
        f"band={verdict_doc['effective_band']} conf={verdict_doc['confidence_status']} | "
        f"boxes={state_doc['box_counts']} | clusters={len(verdict_doc['clusters'])} | "
        f"maint_filtered={state_doc['graduation']['scheduled_maintenance_filtered']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
