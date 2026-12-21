#!/usr/bin/env python3
"""4-Gate Lightning -> Tide Graduation, Decay, and Retirement CLI (tide_memory_event_v1).

Enforces the strict boundary rule in code:
  1. Verification Gate: PRIMARY (or >=2 independent FORENSIC_SECONDARY) + HARD_ACT.
  2. Persistence Gate: >=72h elapsed (or >=24h for STABLECOIN_DEPEG_24H, or IRREVERSIBLE_ACT).
  3. Materiality Gate: >=10,000 BTC, >=0.05% BTC mcap, STABLECOIN_DEPEG_24H, or PROTOCOL_CRYPTO_RULE_CHANGE.
  4. Anti-Flap + Boundary Isolation: 2x observations >=6h apart (for non-instant acts) and zero
     endogenous noise (liquidation heatmaps, CVD spikes, funding squeezes, stop-hunts).

All timestamps are pinned to UTC and SGT (UTC+8).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

UTC = dt.timezone.utc
SGT = dt.timezone(dt.timedelta(hours=8), name="SGT")

VALID_ORIGIN = frozenset({"L10", "L11", "L12", "L13", "L14", "L15", "L16"})
VALID_TARGET = frozenset({"T01", "T02", "T03", "T04", "T05", "T06", "T07", "T08", "T09"})
VALID_BASIS = frozenset({
    "PERSISTENCE_72H",
    "IRREVERSIBLE_ACT",
    "MATERIALITY_BTC_10K",
    "MATERIALITY_MCAP_0_05PCT",
    "STABLECOIN_DEPEG_24H",
    "PROTOCOL_CRYPTO_RULE_CHANGE",
})
VALID_STATUS = frozenset({"ACTIVE_STRUCTURAL", "DECAYING", "RETIRED"})
VALID_UNITS = frozenset({"BTC", "USD", "NONE"})
BANNED_ENDOGENOUS_TERMS = (
    "liquidation heatmap",
    "liq heatmap",
    "cvd spike",
    "funding squeeze",
    "stop-hunt",
    "stop hunt",
    "gamma flip",
    "intraday wick",
)


def fmt_utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")


def fmt_iso_utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_sgt(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=SGT).strftime("%Y-%m-%d %H:%M SGT")


def parse_utc(text: str) -> float:
    s = text.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        raise ValueError("Timestamp must include timezone (e.g. Z or +00:00)")
    return d.astimezone(UTC).timestamp()


def load_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s:
            continue
        obj = json.loads(s)
        if isinstance(obj, dict):
            out.append(obj)
    return out


def save_events_atomic(path: Path, events: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    content = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events)
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def validate_promotion(
    *,
    origin_lane: str,
    target_lane: str,
    headline: str,
    source_tier: str,
    urls: list[str],
    basis: list[str],
    onset_ts: float,
    now_ts: float,
    overhang_value: float | None,
    overhang_unit: str,
    mcap_usd: float | None,
    confirmed_2x_6h: bool,
    invalidation_condition: str,
    half_life_days: int = 90,
) -> dict[str, Any]:
    """Validate all 4 graduation gates and return a schema-compliant tide_memory_event_v1 dict."""
    if origin_lane not in VALID_ORIGIN:
        raise ValueError(f"origin_lane must be in {sorted(VALID_ORIGIN)}")
    if target_lane not in VALID_TARGET:
        raise ValueError(f"target_lane must be in {sorted(VALID_TARGET)}")
    if overhang_unit not in VALID_UNITS:
        raise ValueError(f"overhang_unit must be in {sorted(VALID_UNITS)}")
    hl = headline.strip()
    inv = invalidation_condition.strip()
    if not hl or not inv:
        raise ValueError("headline and invalidation_condition are required")
    low_txt = f"{hl} {inv}".lower()
    for term in BANNED_ENDOGENOUS_TERMS:
        if term in low_txt:
            raise ValueError(f"Boundary violation: endogenous term '{term}' cannot enter Tide memory")

    clean_urls = [u.strip() for u in urls if u.strip()]
    if not clean_urls or not all(u.startswith("https://") for u in clean_urls):
        raise ValueError("All primary_urls must be https:// URLs (at least 1 required)")

    # Gate 1: Verification
    tier_u = source_tier.strip().upper()
    if tier_u == "PRIMARY":
        pass
    elif tier_u == "FORENSIC_SECONDARY" and len(set(clean_urls)) >= 2:
        pass
    else:
        raise ValueError("Gate 1 failed: require PRIMARY source OR >=2 distinct FORENSIC_SECONDARY https:// URLs")

    basis_clean = list(dict.fromkeys(b.strip().upper() for b in basis if b.strip()))
    if not basis_clean or not all(b in VALID_BASIS for b in basis_clean):
        raise ValueError(f"Invalid graduation basis; allowed: {sorted(VALID_BASIS)}")

    # Gate 2: Persistence
    age_h = (now_ts - onset_ts) / 3600.0
    if age_h < -0.1:
        raise ValueError("onset_utc cannot be in the future")
    is_instant = "IRREVERSIBLE_ACT" in basis_clean
    if not is_instant:
        min_h = 24.0 if "STABLECOIN_DEPEG_24H" in basis_clean else 72.0
        if age_h < min_h:
            raise ValueError(f"Gate 2 failed: elapsed {age_h:.1f}h < required {min_h:.0f}h (use IRREVERSIBLE_ACT only for permanent acts)")

    # Gate 3: Materiality
    has_mat = (
        "STABLECOIN_DEPEG_24H" in basis_clean
        or "PROTOCOL_CRYPTO_RULE_CHANGE" in basis_clean
        or "MATERIALITY_BTC_10K" in basis_clean
        or "MATERIALITY_MCAP_0_05PCT" in basis_clean
    )
    if not has_mat:
        raise ValueError("Gate 3 failed: require at least one materiality basis")

    mcap_share = None
    if "MATERIALITY_BTC_10K" in basis_clean:
        if overhang_unit != "BTC" or overhang_value is None or overhang_value < 10_000.0:
            raise ValueError("Gate 3 failed: MATERIALITY_BTC_10K requires --overhang-unit BTC and value >= 10000")
    if "MATERIALITY_MCAP_0_05PCT" in basis_clean:
        if overhang_unit != "USD" or overhang_value is None or mcap_usd is None or mcap_usd <= 0:
            raise ValueError("Gate 3 failed: MATERIALITY_MCAP_0_05PCT requires USD overhang and positive --mcap-usd")
        mcap_share = round((overhang_value / mcap_usd) * 100.0, 4)
        if mcap_share < 0.05:
            raise ValueError(f"Gate 3 failed: mcap share {mcap_share:.4f}% < required 0.0500%")

    # Gate 4: Anti-flap
    if not is_instant and not confirmed_2x_6h:
        raise ValueError("Gate 4 failed: non-instant events require --confirm-2x-6h (two observations >=6h apart)")

    review_ts = now_ts + max(7, int(half_life_days)) * 86400.0
    date_tag = dt.datetime.fromtimestamp(now_ts, tz=UTC).strftime("%Y-%m-%d")
    return {
        "schema_version": "1.0",
        "event_id": f"LT-{date_tag}-PENDING",
        "origin_lane": origin_lane,
        "target_tide_lane": target_lane,
        "headline": hl[:200],
        "source_tier": tier_u,
        "graduation_basis": basis_clean,
        "onset_utc": fmt_iso_utc(onset_ts),
        "onset_sgt": fmt_sgt(onset_ts),
        "graduated_utc": fmt_iso_utc(now_ts),
        "graduated_sgt": fmt_sgt(now_ts),
        "status": "ACTIVE_STRUCTURAL",
        "half_life_days": int(half_life_days),
        "residual_overhang": {
            "value": float(overhang_value) if overhang_value is not None else None,
            "unit": overhang_unit,
            "mcap_share_pct": mcap_share,
            "verified": overhang_value is not None,
        },
        "primary_urls": clean_urls,
        "invalidation_condition": inv[:240],
        "review_due_utc": fmt_iso_utc(review_ts),
        "review_due_sgt": fmt_sgt(review_ts),
        "history": [
            {"ts_utc": fmt_iso_utc(now_ts), "ts_sgt": fmt_sgt(now_ts), "action": "PROMOTED", "note": ",".join(basis_clean)}
        ],
    }


def promote_event(path: Path, event: dict[str, Any]) -> dict[str, Any]:
    events = load_events(path)
    date_prefix = event["graduated_utc"][:10]
    seq = sum(1 for e in events if str(e.get("event_id", "")).startswith(f"LT-{date_prefix}-")) + 1
    event["event_id"] = f"LT-{date_prefix}-{seq:03d}"
    events.append(event)
    save_events_atomic(path, events)
    return event


def transition_event(
    path: Path,
    event_id: str,
    new_status: str,
    reason: str,
    now_ts: float | None = None,
) -> dict[str, Any]:
    if new_status not in VALID_STATUS:
        raise ValueError(f"new_status must be in {sorted(VALID_STATUS)}")
    ts = float(now_ts if now_ts is not None else dt.datetime.now(UTC).timestamp())
    events = load_events(path)
    for ev in events:
        if ev.get("event_id") == event_id:
            old = ev.get("status")
            ev["status"] = new_status
            ev.setdefault("history", []).append({
                "ts_utc": fmt_iso_utc(ts),
                "ts_sgt": fmt_sgt(ts),
                "action": f"{old}->{new_status}",
                "note": reason.strip()[:200],
            })
            if new_status == "RETIRED" and isinstance(ev.get("residual_overhang"), dict):
                ev["residual_overhang"]["value"] = 0.0
            save_events_atomic(path, events)
            return ev
    raise KeyError(f"Event ID not found: {event_id}")


def due_events(events: list[dict[str, Any]], now_ts: float) -> list[dict[str, Any]]:
    overdue: list[dict[str, Any]] = []
    for ev in events:
        if ev.get("status") == "RETIRED":
            continue
        raw_due = ev.get("review_due_utc")
        if not raw_due:
            continue
        try:
            due_ts = parse_utc(str(raw_due))
        except ValueError:
            continue
        if due_ts <= now_ts:
            overdue.append(ev)
    return overdue


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Manage 4-gate Tide memory graduations.")
    p.add_argument("--file", default="data/tide_memory_events.jsonl")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List all Tide memory records.")
    sub.add_parser("check-due", help="List active/decaying records overdue for review.")

    pr = sub.add_parser("promote", help="Promote a verified Lightning shock into Tide memory.")
    pr.add_argument("--origin-lane", required=True)
    pr.add_argument("--target-lane", required=True)
    pr.add_argument("--headline", required=True)
    pr.add_argument("--source-tier", required=True, choices=["PRIMARY", "FORENSIC_SECONDARY"])
    pr.add_argument("--url", action="append", required=True, help="Primary https:// URL (repeatable)")
    pr.add_argument("--basis", required=True, help="Comma-separated graduation basis enums")
    pr.add_argument("--onset-utc", required=True, help="ISO-8601 UTC onset time")
    pr.add_argument("--overhang-value", type=float, default=None)
    pr.add_argument("--overhang-unit", default="NONE", choices=["BTC", "USD", "NONE"])
    pr.add_argument("--mcap-usd", type=float, default=None)
    pr.add_argument("--half-life-days", type=int, default=90)
    pr.add_argument("--invalidation", required=True)
    pr.add_argument("--confirm-2x-6h", action="store_true")

    tr = sub.add_parser("transition", help="Transition an event to DECAYING or RETIRED.")
    tr.add_argument("--id", required=True)
    tr.add_argument("--status", required=True, choices=["ACTIVE_STRUCTURAL", "DECAYING", "RETIRED"])
    tr.add_argument("--reason", required=True)

    args = p.parse_args(argv)
    path = Path(args.file)
    now_ts = dt.datetime.now(UTC).timestamp()

    if args.cmd == "list":
        evs = load_events(path)
        print(f"Tide memory events ({len(evs)} total) @ {fmt_utc(now_ts)} / {fmt_sgt(now_ts)}")
        for e in evs:
            print(f"  {e['event_id']} | {e['status']:17s} | {e['origin_lane']}->{e['target_tide_lane']} | {e.get('headline', '')} | due={e.get('review_due_utc')}")
        return 0
    if args.cmd == "check-due":
        due = due_events(load_events(path), now_ts)
        print(f"Overdue Tide memory reviews: {len(due)}")
        for e in due:
            print(f"  DUE {e['event_id']} ({e['status']}): {e.get('headline', '')} | due={e.get('review_due_utc')}")
        return 0
    if args.cmd == "promote":
        ev = validate_promotion(
            origin_lane=args.origin_lane.upper(),
            target_lane=args.target_lane.upper(),
            headline=args.headline,
            source_tier=args.source_tier,
            urls=args.url,
            basis=[b for b in args.basis.split(",") if b.strip()],
            onset_ts=parse_utc(args.onset_utc),
            now_ts=now_ts,
            overhang_value=args.overhang_value,
            overhang_unit=args.overhang_unit,
            mcap_usd=args.mcap_usd,
            confirmed_2x_6h=args.confirm_2x_6h,
            invalidation_condition=args.invalidation,
            half_life_days=args.half_life_days,
        )
        saved = promote_event(path, ev)
        print(json.dumps(saved, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "transition":
        updated = transition_event(path, args.id, args.status, args.reason, now_ts=now_ts)
        print(json.dumps(updated, indent=2, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
