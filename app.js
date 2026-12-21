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

  const packChip = document.getElementById("pack-no-chip");
  if (packChip) {
    const pno = s.pack_no ?? v.pack_no;
    packChip.textContent = (typeof pno === "number" && Number.isFinite(pno)) ? `Pack #${pno}` : "Pack #—";
  }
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

let reloadResetTimer = null;

async function loadState(manual = false) {
  const btn = document.getElementById("reload-btn");
  if (manual && btn) {
    if (reloadResetTimer) { clearTimeout(reloadResetTimer); reloadResetTimer = null; }
    btn.disabled = true;
    btn.textContent = "Reloading…";
  }
  const started = Date.now();
  try {
    const r = await fetch(`./data/reactive_state.json?_=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    renderState(data);
    const pno = data.pack_no ?? (data.verdict && data.verdict.pack_no);
    const okTxt = (typeof pno === "number" && Number.isFinite(pno)) ? `✓ Pack #${pno}` : "✓ Reloaded";
    document.getElementById("live-msg").textContent = `Reactive hub state loaded (${okTxt}).`;
    if (manual && btn) {
      const wait = Math.max(0, 260 - (Date.now() - started));
      if (wait) await new Promise((res) => setTimeout(res, wait));
      btn.textContent = okTxt;
      btn.disabled = false;
      reloadResetTimer = setTimeout(() => { btn.textContent = "Reload state"; }, 2200);
    }
  } catch (err) {
    document.getElementById("verdict-band").textContent = "■ OFFLINE";
    document.getElementById("verdict-card").setAttribute("data-band", "HARD_VETO");
    document.getElementById("verdict-conf").textContent = String(err);
    if (manual && btn) {
      btn.textContent = "✕ Error";
      btn.disabled = false;
      reloadResetTimer = setTimeout(() => { btn.textContent = "Reload state"; }, 2500);
    }
  }
}

const UTC_FMT = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const SGT_FMT = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Singapore",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function fmtTzNow(fmt, label) {
  const parts = fmt.formatToParts(new Date());
  const map = {};
  for (const p of parts) map[p.type] = p.value;
  return `${map.year}-${map.month}-${map.day} ${map.hour}:${map.minute} ${label}`;
}

function formatAiDataPacket(s) {
  const v = s.verdict || {};
  const pno = s.pack_no ?? v.pack_no;
  const packLabel = (typeof pno === "number" && Number.isFinite(pno)) ? `Pack #${pno}` : "Pack #UNNUMBERED";
  const builtUtc = s.built_utc || v.evaluated_utc || "N/A";
  const builtSgt = s.built_sgt || v.evaluated_sgt || "N/A";
  const copiedUtc = fmtTzNow(UTC_FMT, "UTC");
  const copiedSgt = fmtTzNow(SGT_FMT, "SGT");
  const c = s.box_counts || {};
  const vetoes = Array.isArray(v.active_veto_codes) && v.active_veto_codes.length ? v.active_veto_codes.join(", ") : "NONE";

  const lines = [
    `# BTC Reactive Hub — AI Data Packet (${packLabel})`,
    `- pack_no: ${pno ?? "null"}`,
    `- date_time_utc: ${builtUtc}`,
    `- date_time_sgt: ${builtSgt}`,
    `- copied_utc: ${copiedUtc}`,
    `- copied_sgt: ${copiedSgt}`,
    `- verdict_id: ${v.verdict_id || "N/A"}`,
    `- effective_band: ${v.effective_band || "UNKNOWN"} | confidence_status: ${v.confidence_status || "UNKNOWN"} | active_veto_codes: ${vetoes}`,
    `- box_counts: LIVE ${c.LIVE ?? 0} · PARTIAL ${c.PARTIAL ?? 0} · GAP ${c.GAP ?? 0} · SKIP ${c.SKIP ?? 0}`,
    `- llm_adapter: ${v.llm_adapter || "DISABLED_DETERMINISTIC"}`,
    "",
    "## Master Prompt (Instructions for AI)",
    "Audit this BTC Reactive Hub packet for an unleveraged spot-swing operator:",
    "1. Obey the Strict Boundary Rule: keep Tide (T01-T09), Lightning (L10-L16), and Endogenous (E01-E12) separate — never blend internal mechanics into exogenous reads.",
    "2. Flag any STALE, PARTIAL, DEGRADED_UNAVAILABLE, GAP, SKIP, or ESTIMATED inputs explicitly; never invent missing data or assume unstated facts.",
    "3. Audit Step 1-3: verify which clusters truly drive direction vs routine noise, challenge Step 2 ('how much is priced in?' and 'what was not said?'), and state whether any WIND or HARD_VETO code warrants pausing resting buy limits.",
    "4. Check advisory handoff_to_gate flags without overriding BTC-GATE-Protocol automatically. Keep all timestamps strictly in UTC and SGT (UTC+8).",
    "5. Answer concisely: (a) Bottom-line posture, (b) Top 1-3 drivers, (c) Priced-in / Devil's Advocate check, (d) Data gaps or caveats, (e) What to watch next.",
    "",
    "## 28-Box Live Snapshot",
  ];

  for (const grp of ["TIDE", "LIGHTNING", "ENDOGENOUS"]) {
    lines.push(`### ${grp}`);
    for (const b of (s.boxes || []).filter((x) => x.group === grp)) {
      const tag = b.tag ? ` [${b.tag}]` : "";
      lines.push(`- ${b.id} [${b.status}]${tag} ${b.title}: ${b.reading || "N/A"} (${b.detail || "—"})`);
    }
  }

  lines.push("", "## Synthesis Verdict JSON (synthesis_verdict_v1)", "```json", JSON.stringify(v, null, 2), "```");
  return lines.join("\n");
}

async function copyText(txt, btnId, okLabel, idleLabel) {
  const btn = document.getElementById(btnId);
  try {
    await navigator.clipboard.writeText(txt);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = txt;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  btn.textContent = okLabel;
  setTimeout(() => { btn.textContent = idleLabel; }, 2000);
}

async function copyAiPacket() {
  if (!lastState || !lastState.verdict) return;
  await copyText(formatAiDataPacket(lastState), "copy-btn", "✓ Copied packet", "Copy AI packet");
}

async function copyRawJson() {
  if (!lastState || !lastState.verdict) return;
  await copyText(JSON.stringify(lastState.verdict, null, 2), "copy-raw-btn", "✓ Copied JSON", "Raw JSON");
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("reload-btn").addEventListener("click", () => loadState(true));
  document.getElementById("copy-btn").addEventListener("click", copyAiPacket);
  document.getElementById("copy-raw-btn").addEventListener("click", copyRawJson);
  loadState(false);
});
