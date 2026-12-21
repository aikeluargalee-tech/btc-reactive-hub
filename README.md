# btc-reactive-hub

Read-only, zero-dependency **28-Box Reactive Architecture Hub** implementing `synthesis_verdict_v1` and the `tide_memory_events.jsonl` graduation queue over the 5 live published upstream JSON feeds (`BTC-AI-Navigator`, `BTC-GATE-Protocol`, `btc-news-radar`, `btc-macro-shock-matrix`, and `btc-coinglass-snapshot`).

- **Zero exchange API polling · Zero duplicate math · Zero LLM spend** (`llm_adapter: "DISABLED_DETERMINISTIC"`).
- **Strict Boundary Rule:** Exogenous (`T01–T09` Tide, `L10–L16` Lightning) and Endogenous (`E01–E12`) stay partitioned; future scheduled maintenance is filtered out before Lightning clustering.
- **Timestamps:** Pinned exclusively to **`UTC`** and **`SGT` (`UTC+8`)**.

## Run locally
```powershell
python -m unittest discover -s tests -v
python engine.py
python -m http.server 8795 --bind 127.0.0.1
```
Open `http://127.0.0.1:8795/`.
