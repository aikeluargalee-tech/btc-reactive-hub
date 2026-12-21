/* btc-reactive-hub — safe DOM renderer (createElement + textContent only).
 * All timestamps pinned to UTC and Asia/Singapore (SGT, UTC+8).
 */
"use strict";

const ST_GLYPH = { LIVE: "✓", PARTIAL: "◐", GAP: "○", SKIP: "⊘" };
const BAND_META = {
  AMBIENT: "● AMBIENT",
  WIND: "▲ WIND",
  HARD_VETO: "■ HARD_VETO",
};

let lastState = null;

function el(tag, attrs = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === "className") n.className = v;
    else n.setAttribute(k, String(v));
  }
  for (const c of children) {
    if (c === null || c === undefined) continue;
    n.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return n;
}

function safeHref(url) {
  try {
    const p = new URL(String(url || ""));
    return p.protocol === "https:" ? p.toString() : null;
  } catch {
    return null;
  }
}

function renderBoxCard(b) {
  const badges = [el("span", { className: "badge", "data-st": b.status }, `${ST_GLYPH[b.status] || "?"} ${b.status}`)];
  if (b.tag) badges.push(el("span", { className: "badge", "data-st": b.tag }, b.tag));
  return el(
    "article",
    { className: "box-card", "data-status": b.status, "data-tag": b.tag || "" },
    el("div", { className: "box-head" }, el("span", { className: "box-id" }, b.id), el("div", { className: "box-badges" }, ...badges)),
    el("h3", { className: "box-title" }, b.title),
    el("p", { className: "box-reading" }, b.reading || "N/A"),
    el("p", { className: "box-detail" }, b.detail || ""),
    el("p", { className: "box-owner" }, `Owner: ${b.owner || "—"}`)
  );
}

function renderState(s) {
  lastState = s;
  const v = s.verdict || {};
  const band = BAND_META[v.effective_band] ? v.effective_band : "AMBIENT";
  const vc = document.getElementById("verdict-card");
  vc.setAttribute("data-band", band);
  document.getElementById("verdict-band").textContent = BAND_META[band];
  document.getElementById("verdict-conf").textContent = `confidence: ${v.confidence_status || "UNKNOWN"} · ${v.llm_adapter || "DETERMINISTIC"}`;

  document.getElementById("ts-utc").textContent = s.built_utc || "N/A";
  document.getElementById("ts-sgt").textContent = s.built_sgt || "N/A";

  const sh = s.source_health || {};
  const strip = document.getElementById("source-strip");
  const pills = [];
  for (const [k, label] of [["nav", "NAV"], ["gate", "GATE"], ["news", "NEWS"], ["macro", "MATRIX"], ["coinglass", "CG"]]) {
    const rec = sh[k] || {};
    const st = String(rec.status || "OFFLINE").toUpperCase();
    const okFlag = (st === "OK" || st === "HEALTHY" || st === "GREEN_NOISE") ? "true" : (st === "OFFLINE" ? "bad" : "warn");
    const extra = rec.age_h !== null && rec.age_h !== undefined ? ` ${rec.age_h.toFixed(1)}h` : (rec.age_min !== null && rec.age_min !== undefined ? ` ${rec.age_min.toFixed(0)}m` : "");
    pills.push(el("li", {}, el("span", { className: "src-pill", "data-ok": okFlag }, `${label}: ${st}${extra}`)));
  }
  strip.replaceChildren(...pills);

  const bc = s.box_counts || {};
  document.getElementById("cnt-live").textContent = String(bc.LIVE || 0);
  document.getElementById("cnt-partial").textContent = String(bc.PARTIAL || 0);
  document.getElementById("cnt-gap").textContent = String(bc.GAP || 0);
  document.getElementById("cnt-skip").textContent = String(bc.SKIP || 0);
  document.getElementById("gate-verdict-chip").textContent = (s.gate_summary && s.gate_summary.verdict) || "OFFLINE";
  document.getElementById("veto-count-chip").textContent = String((v.active_veto_codes || []).length);

  const boxes = s.boxes || [];
  document.getElementById("grid-tide").replaceChildren(...boxes.filter((b) => b.group === "TIDE").map(renderBoxCard));
  document.getElementById("grid-lightning").replaceChildren(...boxes.filter((b) => b.group === "LIGHTNING").map(renderBoxCard));
  document.getElementById("grid-endo").replaceChildren(...boxes.filter((b) => b.group === "ENDOGENOUS").map(renderBoxCard));

  // Graduation bridge
  const g = s.graduation || {};
  document.getElementById("bridge-metrics").replaceChildren(
    el("span", { className: "stat-pill" }, `Tide memory active: ${g.memory_active_count || 0}`),
    el("span", { className: "stat-pill" }, `Reviews due: ${g.memory_review_due_count || 0}`),
    el("span", { className: "stat-pill" }, `Candidates: ${(g.candidates || []).length}`),
    el("span", { className: "stat-pill" }, `Maint. filtered: ${g.scheduled_maintenance_filtered || 0}`)
  );
  const gBody = [];
  for (const c of g.candidates || []) {
    const href = safeHref(c.url);
    gBody.push(
      el("div", { className: "item-row" },
        el("strong", {}, `[${c.origin_lane}] ${c.headline}`),
        el("span", { className: "muted" }, `${c.earliest_pub_utc || "?"} / ${c.earliest_pub_sgt || "?"} · ${c.source_tier}`),
        href ? el("a", { href, target: "_blank", rel: "noopener noreferrer" }, "Open primary source") : null
      )
    );
  }
  for (const m of g.scheduled_samples || []) {
    gBody.push(el("div", { className: "item-row" }, el("span", { className: "muted" }, `Filtered maintenance (${m.source_id}): ${m.title} · ${m.published_utc || "planned"}`)));
  }
  if (!gBody.length) gBody.push(el("p", { className: "muted" }, "No graduation candidates or scheduled maintenance entries."));
  document.getElementById("grad-body").replaceChildren(...gBody);

  // Synthesis pipeline
  const clusters = v.clusters || [];
  const tCount = clusters.filter((c) => c.stream === "TIDE").length;
  const lCount = clusters.filter((c) => c.stream === "LIGHTNING").length;
  document.getElementById("s1-summary").textContent = `${clusters.length} active cluster(s) (${lCount} Lightning · ${tCount} Tide). Future scheduled maintenance & T2/T3 commentary stripped.`;

  const scores = clusters.map((c) => (c.devils_advocate ? c.devils_advocate.priced_in_score : null));
  const nullCount = scores.filter((x) => x === null).length;
  const daText = clusters.length === 0
    ? "No active clusters to challenge. Endogenous ctx ready for next alert."
    : (nullCount > 0 ? `Fail-closed: ${nullCount}/${clusters.length} cluster(s) set priced_in_score = null (stale/missing inputs).` : `Scored ${clusters.length} cluster(s): [${scores.join(", ")}].`);
  document.getElementById("s2-summary").textContent = daText;

  const vcodes = v.active_veto_codes || [];
  document.getElementById("s3-summary").textContent = vcodes.length
    ? `Band ${band} · Active veto codes: ${vcodes.join(", ")}`
    : `Band ${band} · Zero active veto codes. GATE retains final execution brakes.`;

  const hf = v.handoff_to_gate || {};
  document.getElementById("handoff-flags").replaceChildren(
    el("span", { className: "stat-pill" }, `advisory_only: ${hf.advisory_only}`),
    el("span", { className: "stat-pill" }, `suggest_layer_g_shock: ${hf.suggest_layer_g_shock}`),
    el("span", { className: "stat-pill" }, `veto_btc_to_usdt: ${hf.veto_btc_to_usdt_rotation}`),
    el("span", { className: "stat-pill" }, `block_deposits: ${hf.block_exchange_deposits}`),
    el("span", { className: "stat-pill" }, `freeze_onchain: ${hf.freeze_onchain_actions}`)
  );

  document.getElementById("cluster-count").textContent = String(clusters.length);
  const cNodes = clusters.map((c) => {
    const da = c.devils_advocate || {};
    const rx = c.reaction || {};
    return el("div", { className: "item-row" },
      el("strong", {}, `[${c.stream} · ${(c.lanes || []).join(",")}] ${c.root_driver}`),
      el("span", { className: "muted" }, `${c.source_tier} · ${c.independent_sources_n} src · priced_in=${da.priced_in_score === null ? "null" : da.priced_in_score} · band=${rx.band} (${rx.rule_triggered})`),
      el("span", { className: "muted" }, `Counter-thesis: ${da.counter_thesis || "—"}`)
    );
  });
  if (!cNodes.length) cNodes.push(el("p", { className: "muted" }, "Zero active clusters in trailing 72h window."));
  document.getElementById("cluster-body").replaceChildren(...cNodes);

  // Footer source links
  const srcs = s.sources || {};
  const links = [];
  for (const [k, meta] of Object.entries(srcs)) {
    const href = safeHref(meta.dashboard_url);
    if (href) {
      if (links.length) links.push(document.createTextNode(" · "));
      links.push(el("a", { href, target: "_blank", rel: "noopener noreferrer" }, meta.name || k));
    }
  }
  document.getElementById("footer-links").replaceChildren(...links);
}

async function loadState() {
  try {
    const r = await fetch(`./data/reactive_state.json?_=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    renderState(await r.json());
    document.getElementById("live-msg").textContent = "Reactive hub state loaded.";
  } catch (err) {
    document.getElementById("verdict-band").textContent = "■ OFFLINE";
    document.getElementById("verdict-card").setAttribute("data-band", "HARD_VETO");
    document.getElementById("verdict-conf").textContent = String(err);
  }
}

async function copyVerdict() {
  if (!lastState || !lastState.verdict) return;
  const txt = JSON.stringify(lastState.verdict, null, 2);
  const btn = document.getElementById("copy-btn");
  try {
    await navigator.clipboard.writeText(txt);
    btn.textContent = "✓ Copied JSON";
  } catch {
    const ta = document.createElement("textarea");
    ta.value = txt;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    btn.textContent = "✓ Copied JSON";
  }
  setTimeout(() => { btn.textContent = "Copy synthesis JSON"; }, 2000);
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("reload-btn").addEventListener("click", loadState);
  document.getElementById("copy-btn").addEventListener("click", copyVerdict);
  loadState();
});
