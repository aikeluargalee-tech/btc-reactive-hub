"""Unit tests for btc-reactive-hub deterministic synthesis, firewalls, and 28-box matrix."""

from __future__ import annotations

import datetime as dt
import re
import unittest
from pathlib import Path

import engine

ROOT = Path(__file__).resolve().parent.parent


def _nav(ts: float, **extra) -> dict:
    base = {
        "built_ts": ts,
        "complete": True,
        "spot_flow": {
            "live_spot_ref": 46000.0,
            "venue_spread_pct": 0.08,
            "coinbase_premium_bps": -5.0,
            "spot_cvd_btc": {"24h": 120.0},
            "l2_order_book": {"bands": {"1.0": {"imb_pct": 1.2}}},
        },
        "structure": {"d1": {"ema21": 49000.0, "sma200": 68000.0}, "volume_profile": {"poc": 46800.0}},
        "derivs": {
            "okx_funding_percentile_90d": 50.0,
            "funding_8h_pct": {"okx": 0.003},
            "basis_pct": {"okx": -0.02},
            "perp_cvd_btc": {"7d": -1000.0},
            "coinglass_btc_global": {"global_oi_usd": 35e9, "oi_mcap_pctl": 60.0, "btc_liq_total_24h_usd": 90e6},
            "options": {"dvol": 65.0, "dvol_percentile": 70.0, "put_call_oi_ratio": 0.78, "max_pain_usd": 46000.0},
        },
        "onchain": {"mvrv": 0.93, "sopr": 1.01, "exchange_netflow": -1500.0, "nupl": -0.05, "supply_in_profit_pct": 51.0},
        "flows": {"us_spot_etf_netflow_usd": {"1d": 10e6, "20d": -500e6}, "stablecoin_pegged_usd": {"supply_usd": 280e9, "change_7d_pct": -0.5}},
        "macro": {
            "us10y": {"value": 4.9}, "real10y": {"value": 2.8}, "dxy": {"value": 106.0},
            "vix": {"value": 17.0}, "spx": {"value": 7200.0}, "btc_spx_corr": {"value": 0.5}, "btc_gold_z52": -1.5,
            "fear_greed": {"value": 30, "classification": "Fear"},
            "catalyst_schedule": {"shock_flag": {"active": False}},
        },
        "network": {
            "fees_sat_vb": {"fastest": 2}, "mempool": {"tx_count": 40000},
            "mining": {"hashrate_eh_s_latest": 900.0, "hashrate_eh_s_30d_change_pct": -5.0, "difficulty_est_change_pct": -2.0},
            "tip_canary": {"mempool_height": 981036, "blockstream_height": 981036, "split_alert": False},
        },
    }
    base.update(extra)
    return base


def _gate(ts: float, pack_no: int = 26) -> tuple[dict, dict]:
    iso = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    gp = {
        "report_number": pack_no, "evaluated_utc": iso, "verdict": "WAIT",
        "layer_g": {"status": "CLEAR"}, "layer_a": {"band_status": "MID_RANGE"},
        "layer_t": {"state": "BEAR"}, "layer_e": {"state": "ALL_HOSTILE"},
        "anchors": {"support": {"price": 42500.0}, "resistance": {"price": 51100.0}, "invalidation": {"price": 40800.0}},
    }
    gm = {"pack_no": pack_no, "evaluated_utc": iso, "built_ts": ts}
    return gp, gm


class HubTests(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 21, 7, 25, 0, tzinfo=dt.timezone.utc).timestamp()

    def test_28_boxes_and_future_maintenance_filtered(self) -> None:
        gp, gm = _gate(self.NOW - 1800)
        news = {
            "generated_at_utc": engine.fmt_iso_utc(self.NOW - 300),
            "items": [
                {
                    "item_id": "1",
                    "source": {"source_id": "cloudflare_status", "name": "Cloudflare", "tier": "T1"},
                    "title": "IAD (Ashburn) on 2027-01-26",
                    "published_at_utc": "2027-01-26T07:00:00Z",
                    "first_seen_at_utc": engine.fmt_iso_utc(self.NOW - 600),
                    "is_commentary_like": False,
                },
                {
                    "item_id": "2",
                    "source": {"source_id": "kraken_status", "name": "Kraken", "tier": "T1"},
                    "title": "PNUT Deposits - Upcoming Migration",
                    "published_at_utc": "2026-12-21T07:00:00Z",
                    "is_commentary_like": False,
                },
            ],
        }
        state, verdict = engine.compile_state(
            nav=_nav(self.NOW - 600), gate_pack=gp, gate_metrics=gm,
            news_latest=news, news_status={"overall_status": "HEALTHY", "last_successful_cycle_at_utc": engine.fmt_iso_utc(self.NOW - 300)},
            macro_ev={"alert_state": "GREEN_NOISE", "timestamp_utc": engine.fmt_iso_utc(self.NOW - 600)},
            cg_latest={"generated": engine.fmt_iso_utc(self.NOW - 1200), "batch": 23},
            now_ts=self.NOW,
        )
        self.assertEqual(len(state["boxes"]), 28)
        self.assertEqual(verdict["effective_band"], "AMBIENT")
        self.assertEqual(len(verdict["clusters"]), 0)
        self.assertEqual(state["graduation"]["scheduled_maintenance_filtered"], 2)

    def test_l13_tip_split_triggers_hard_veto(self) -> None:
        nav = _nav(self.NOW - 600)
        nav["network"]["tip_canary"]["split_alert"] = True
        gp, gm = _gate(self.NOW - 1800)
        _, verdict = engine.compile_state(
            nav=nav, gate_pack=gp, gate_metrics=gm, news_latest={"items": []}, news_status={"overall_status": "HEALTHY"},
            macro_ev={"alert_state": "GREEN_NOISE"}, cg_latest={"generated": engine.fmt_iso_utc(self.NOW - 600)}, now_ts=self.NOW,
        )
        self.assertEqual(verdict["effective_band"], "HARD_VETO")
        self.assertIn("VETO_PROTOCOL_OR_CHAIN_SPLIT", verdict["active_veto_codes"])
        self.assertTrue(verdict["handoff_to_gate"]["freeze_onchain_actions"])

    def test_stale_nav_forces_null_priced_in_score(self) -> None:
        gp, gm = _gate(self.NOW - 1800)
        news = {
            "items": [{
                "item_id": "x",
                "source": {"source_id": "cisa_advisories", "name": "CISA", "tier": "T1"},
                "title": "Critical zero-day advisory issued",
                "published_at_utc": engine.fmt_iso_utc(self.NOW - 1800),
                "is_commentary_like": False,
            }]
        }
        _, verdict = engine.compile_state(
            nav=_nav(self.NOW - 5 * 3600), gate_pack=gp, gate_metrics=gm,
            news_latest=news, news_status={"overall_status": "HEALTHY"},
            macro_ev={"alert_state": "GREEN_NOISE"}, cg_latest=None, now_ts=self.NOW,
        )
        self.assertEqual(verdict["confidence_status"], "DEGRADED_UNAVAILABLE")
        self.assertIsNone(verdict["clusters"][0]["devils_advocate"]["priced_in_score"])

    def test_gate_torn_read_fails_closed(self) -> None:
        gp, gm = _gate(self.NOW - 1800, pack_no=26)
        gm["pack_no"] = 25
        state, verdict = engine.compile_state(
            nav=_nav(self.NOW - 600), gate_pack=gp, gate_metrics=gm, news_latest={"items": []}, news_status={"overall_status": "HEALTHY"},
            macro_ev={"alert_state": "GREEN_NOISE"}, cg_latest=None, now_ts=self.NOW,
        )
        self.assertTrue(state["source_health"]["gate"]["torn"])
        self.assertEqual(verdict["effective_band"], "HARD_VETO")
        self.assertIn("VETO_DATA_FAIL_CLOSED", verdict["active_veto_codes"])

    def test_step2_routine_headline_not_marked_priced_in_by_low_fng(self) -> None:
        """Routine T09/L12 headlines during GREEN_NOISE must score 0 (neutral), not +1 just because F&G <= 15."""
        nav = _nav(self.NOW - 600)
        nav["macro"]["fear_greed"] = {"value": 14, "classification": "Extreme Fear"}
        gp, gm = _gate(self.NOW - 1800)
        news = {
            "items": [
                {
                    "item_id": "a",
                    "source": {"source_id": "coindesk_all", "name": "CoinDesk", "tier": "T2"},
                    "title": "Payment app explores stablecoin pilot in Korea",
                    "published_at_utc": engine.fmt_iso_utc(self.NOW - 1800),
                    "is_commentary_like": False,
                },
                {
                    "item_id": "b",
                    "source": {"source_id": "gn_btc_breaking", "name": "GN", "tier": "T3"},
                    "title": "BTC price range on Dec 21 Crypto Prediction Market",
                    "published_at_utc": engine.fmt_iso_utc(self.NOW - 1200),
                    "is_commentary_like": False,
                },
            ]
        }
        _, verdict = engine.compile_state(
            nav=nav, gate_pack=gp, gate_metrics=gm, news_latest=news, news_status={"overall_status": "HEALTHY"},
            macro_ev={"alert_state": "GREEN_NOISE"}, cg_latest={"generated": engine.fmt_iso_utc(self.NOW - 600), "snapshot": {"price_chg_24h": -1.2}},
            now_ts=self.NOW,
        )
        self.assertEqual(len(verdict["clusters"]), 1)  # prediction-market noise filtered
        self.assertEqual(verdict["clusters"][0]["devils_advocate"]["priced_in_score"], 0)
        self.assertEqual(verdict["llm_adapter"], "DISABLED_DETERMINISTIC")

    def test_tide_memory_4gate_validation_and_lifecycle(self) -> None:
        import tempfile
        import tide_memory as tm

        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "tide.jsonl"
            # Reject endogenous contamination
            with self.assertRaises(ValueError):
                tm.validate_promotion(
                    origin_lane="L10", target_lane="T05", headline="Big liquidation heatmap sweep",
                    source_tier="PRIMARY", urls=["https://example.com/a"], basis=["IRREVERSIBLE_ACT", "PROTOCOL_CRYPTO_RULE_CHANGE"],
                    onset_ts=self.NOW - 80 * 3600, now_ts=self.NOW, overhang_value=None, overhang_unit="NONE",
                    mcap_usd=None, confirmed_2x_6h=True, invalidation_condition="Resolved",
                )
            # Reject non-instant without anti-flap 2x6h flag
            with self.assertRaises(ValueError):
                tm.validate_promotion(
                    origin_lane="L10", target_lane="T05", headline="Exchange withdrawals halted",
                    source_tier="PRIMARY", urls=["https://example.com/a"], basis=["PERSISTENCE_72H", "MATERIALITY_BTC_10K"],
                    onset_ts=self.NOW - 80 * 3600, now_ts=self.NOW, overhang_value=12000, overhang_unit="BTC",
                    mcap_usd=None, confirmed_2x_6h=False, invalidation_condition="Resumed",
                )
            # Accept valid 4-gate promotion + transition + overdue detection
            ev = tm.validate_promotion(
                origin_lane="L10", target_lane="T05", headline="Exchange withdrawals halted >=72h",
                source_tier="PRIMARY", urls=["https://example.com/status"], basis=["PERSISTENCE_72H", "MATERIALITY_BTC_10K"],
                onset_ts=self.NOW - 80 * 3600, now_ts=self.NOW, overhang_value=12500, overhang_unit="BTC",
                mcap_usd=None, confirmed_2x_6h=True, invalidation_condition="Distribution settled", half_life_days=30,
            )
            saved = tm.promote_event(jf, ev)
            self.assertTrue(saved["event_id"].endswith("-001"))
            self.assertEqual(len(tm.due_events([saved], self.NOW + 40 * 86400)), 1)
            retired = tm.transition_event(jf, saved["event_id"], "RETIRED", "Settled", now_ts=self.NOW + 100)
            self.assertEqual(retired["status"], "RETIRED")
            self.assertEqual(retired["residual_overhang"]["value"], 0.0)
            self.assertEqual(len(tm.due_events([retired], self.NOW + 40 * 86400)), 0)

    def test_sentinel_tripwires_and_allowlist(self) -> None:
        import lightning_sentinel as ls

        pegs_storm = ls.evaluate_stablecoin_pegs({"coinbase_usdt": 0.985, "kraken_usdt": 0.987, "bitstamp_usdc": 1.000})
        self.assertTrue(pegs_storm["depeg_alert"])
        pub, alerts = ls.evaluate_sentinel_status(
            tip={"ok": True, "mempool_height": 981040, "blockstream_height": 981040, "diff": 0, "hashes_match": True, "split_alert": False},
            pegs=pegs_storm,
            news_latest={"items": []},
            now_ts=self.NOW,
            telegram_active=False,
        )
        self.assertEqual(pub["alarm_state"], "STORM")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(set(pub.keys()), {"schema_version", "built_ts", "evaluated_utc", "evaluated_sgt", "alarm_state", "summary", "telegram_active", "gaps"})

        # Single-venue dip is WATCH, not STORM
        pegs_warn = ls.evaluate_stablecoin_pegs({"coinbase_usdt": 0.985, "kraken_usdt": 0.999})
        self.assertFalse(pegs_warn["depeg_alert"])
        self.assertTrue(pegs_warn["single_venue_warn"])

    def test_pack_no_and_ai_packet_headers(self) -> None:
        now = dt.datetime(2026, 12, 21, 9, 0, 0, tzinfo=dt.timezone.utc).timestamp()
        gp, gm = _gate(now - 600)
        st, vd = engine.compile_state(
            nav=_nav(now - 300),
            gate_pack=gp,
            gate_metrics=gm,
            news_latest={"generated_at_utc": "2026-12-21T08:50:00Z", "items": []},
            news_status={"overall_status": "OK", "last_successful_cycle_at_utc": "2026-12-21T08:50:00Z"},
            macro_ev={"timestamp_utc": "2026-12-21T08:50:00Z", "alert_state": "GREEN_NOISE"},
            cg_latest={"generated": "2026-12-21T08:00:00Z", "batch": 23},
            now_ts=now,
            pack_no=7,
        )
        self.assertEqual(st["pack_no"], 7)
        self.assertEqual(vd["pack_no"], 7)
        app_txt = (ROOT / "app.js").read_text(encoding="utf-8")
        for token in ("Master Prompt", "pack_no:", "date_time_utc:", "date_time_sgt:", "Pack #"):
            self.assertIn(token, app_txt)

    def test_security_and_timezone_hygiene(self) -> None:
        bad_tz = re.compile(r"\b(EST|EDT|PST|PDT|CST|CDT|GMT|JST)\b")
        for fn in ("engine.py", "tide_memory.py", "lightning_sentinel.py", "index.html", "app.js"):
            p = ROOT / fn
            if p.exists():
                self.assertIsNone(bad_tz.search(p.read_text(encoding="utf-8")), f"Forbidden TZ in {fn}")
        app_js = ROOT / "app.js"
        if app_js.exists():
            txt = app_js.read_text(encoding="utf-8")
            for sink in ("innerHTML", "outerHTML", "document.write", "eval("):
                self.assertNotIn(sink, txt, f"Unsafe DOM sink {sink} in app.js")


if __name__ == "__main__":
    unittest.main()
