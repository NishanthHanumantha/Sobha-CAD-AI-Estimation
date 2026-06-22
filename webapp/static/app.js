"use strict";

const $ = (id) => document.getElementById(id);

let SLAB = { file: null, jobId: null, analysis: null };
let BEAM = { file: null, jobId: null };

// ---- Mode tabs -------------------------------------------------------------
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    const mode = tab.getAttribute("data-mode");
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    if (mode === "slab") {
      show("slab-flow");
      hide("beam-flow");
    } else {
      hide("slab-flow");
      show("beam-flow");
    }
  });
});

// ---- Slab: upload ----------------------------------------------------------
setupDrop("slab-drop", "slab-file", "slab-drop-text", "btn-analyze", (f) => {
  SLAB.file = f;
});

function slabForm() {
  const fd = new FormData();
  fd.append("dxf", SLAB.file);
  fd.append("use_llm", $("use_llm").checked);
  fd.append("default_thickness_mm", $("default_thickness_mm").value || "150");
  fd.append("title_filter", $("title_filter").value || "");
  return fd;
}

$("btn-analyze").addEventListener("click", async () => {
  clearErr("analyze-err");
  const btn = $("btn-analyze");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>Analyzing…';
  try {
    const res = await fetch("/api/slab/analyze", { method: "POST", body: slabForm() });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Analysis failed");
    SLAB.jobId = data.job_id;
    SLAB.analysis = data;
    renderSlabReview(data);
    show("slab-card-review");
    hide("slab-card-upload");
  } catch (e) {
    showErr("analyze-err", e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Analyze";
  }
});

function renderSlabReview(data) {
  const s = data.summary;
  $("prelim-stats").innerHTML = statBlocks([
    ["Floors", s.floors_detected],
    ["Slabs (bound)", `${s.slabs_total} (${s.slabs_bound})`],
    ["Concrete m³", s.total_concrete_m3],
    ["Shuttering m²", s.total_shuttering_m2],
  ]);

  const rows = (s.floors || []).map((f) => `
    <tr><td>${escapeHtml(f.floor)}</td>
        <td class="num">${(f.thickness_m * 1000).toFixed(0)}</td>
        <td class="num">${f.tag_instances}</td>
        <td class="num">${f.bound}</td>
        <td class="num">${f.concrete_m3}</td>
        <td class="num">${f.shuttering_m2}</td></tr>`).join("");
  $("floors-table").innerHTML = `<table><thead><tr>
      <th>Floor</th><th class="num">Thk mm</th><th class="num">Tags</th>
      <th class="num">Bound</th><th class="num">Conc m³</th><th class="num">Shut m²</th>
    </tr></thead><tbody>${rows}</tbody></table>`;

  const thk = data.proposals.thickness || [];
  $("thk-list").innerHTML = thk.map((t) => {
    const conf = t.confidence != null ? `${Math.round(t.confidence * 100)}%` : "—";
    return `<div class="item" data-floor="${escapeAttr(t.floor)}">
      <div class="hd"><b>${escapeHtml(t.floor)}</b>
        <span class="pill warn">assumption · conf ${conf}</span></div>
      <div class="rationale">${escapeHtml(t.rationale || "")}</div>
      <label>Slab thickness (mm)</label>
      <input class="mm-input thk-mm" type="number" value="${t.applied_mm}" />
    </div>`;
  }).join("");
  thk.length ? show("section-thk") : hide("section-thk");

  const tags = data.proposals.tag_corrections || [];
  $("tag-list").innerHTML = tags.map((c) => {
    const conf = c.confidence != null ? `${Math.round(c.confidence * 100)}%` : "—";
    const pill = c.auto_applied ? '<span class="pill auto">high confidence</span>'
                                : '<span class="pill warn">needs review</span>';
    return `<div class="item">
      <div class="hd">
        <div class="check" style="margin:0">
          <input type="checkbox" class="tag-cb" data-from="${escapeAttr(c.from)}" ${c.auto_applied ? "checked" : ""} />
          <label>Fix <b>${escapeHtml(c.from)}</b> &rarr; <b>${escapeHtml(c.to)}</b></label>
        </div>${pill}<span class="muted">conf ${conf}</span>
      </div>
      <div class="rationale">${escapeHtml(c.rationale || "")}</div>
    </div>`;
  }).join("");
  tags.length ? show("section-tags") : hide("section-tags");

  const binds = data.proposals.slab_bindings || [];
  $("binding-list").innerHTML = binds.map((b) => {
    const conf = b.confidence != null ? `${Math.round(b.confidence * 100)}%` : "—";
    const dist = b.distance_m != null ? `${b.distance_m} m` : "—";
    return `<div class="item">
      <div class="hd">
        <div class="check" style="margin:0">
          <input type="checkbox" class="bind-cb" data-tag="${escapeAttr(b.tag)}" checked />
          <label>Bind <b>${escapeHtml(b.tag)}</b> &rarr; panel <b>${escapeHtml(b.suggested || "?")}</b></label>
        </div>
        <span class="pill warn">needs review</span>
        <span class="muted">conf ${conf} · ${dist}</span>
      </div>
      <div class="rationale">${escapeHtml(b.rationale || "")}</div>
    </div>`;
  }).join("");
  binds.length ? show("section-bindings") : hide("section-bindings");

  const orphans = data.proposals.orphan_tags || [];
  $("orphan-list").innerHTML = orphans.map((o) => {
    const conf = o.confidence != null ? `${Math.round(o.confidence * 100)}%` : "—";
    const tag = o.tag || o.suggested || o.fallback || "?";
    return `<div class="item">
      <div class="hd">
        <div class="check" style="margin:0">
          <input type="checkbox" class="orphan-cb" data-tag="${escapeAttr(tag)}" checked />
          <label>Panel <b>${escapeHtml(tag)}</b></label>
        </div>
        <span class="pill warn">missing tag</span>
      </div>
      <div class="rationale">${escapeHtml(o.rationale || "")}</div>
    </div>`;
  }).join("");
  orphans.length ? show("section-orphans") : hide("section-orphans");

  const unbound = data.proposals.unbound_estimates || [];
  $("unbound-list").innerHTML = unbound.map((u) => {
    const conf = u.confidence != null ? `${Math.round(u.confidence * 100)}%` : "—";
    return `<div class="item">
      <div class="hd">
        <div class="check" style="margin:0">
          <input type="checkbox" class="unbound-cb" data-tag="${escapeAttr(u.tag)}" checked />
          <label>Estimate <b>${escapeHtml(u.tag)}</b></label>
        </div>
        <span class="pill warn">needs review</span>
        <span class="muted">conf ${conf}</span>
      </div>
      <div class="rationale">${escapeHtml(u.rationale || "")}</div>
    </div>`;
  }).join("");
  unbound.length ? show("section-unbound") : hide("section-unbound");

  const man = data.proposals.manual_floors || [];
  $("manual-list").innerHTML = man.map((m) => `<div class="item" data-floor="${escapeAttr(m.floor)}">
    <div class="hd"><b>${escapeHtml(m.floor)}</b>
      <span class="muted">detected ${m.detected_area_m2} m²</span></div>
    <input class="area-input man-area" type="text" placeholder="Area m² or LxB panels" />
  </div>`).join("");
  man.length ? show("section-manual") : hide("section-manual");
}

function collectConfirmations() {
  const thickness = {};
  document.querySelectorAll("#thk-list .item").forEach((el) => {
    const floor = el.getAttribute("data-floor");
    const mm = el.querySelector(".thk-mm").value;
    if (mm) thickness[floor] = Number(mm);
  });
  const tag_corrections = [];
  document.querySelectorAll("#tag-list .tag-cb").forEach((cb) => {
    if (cb.checked) tag_corrections.push(cb.getAttribute("data-from"));
  });
  const slab_bindings = [];
  document.querySelectorAll("#binding-list .bind-cb").forEach((cb) => {
    if (cb.checked) slab_bindings.push(cb.getAttribute("data-tag"));
  });
  const unbound_estimates = [];
  document.querySelectorAll("#unbound-list .unbound-cb").forEach((cb) => {
    if (cb.checked) unbound_estimates.push(cb.getAttribute("data-tag"));
  });
  const orphan_tags = [];
  document.querySelectorAll("#orphan-list .orphan-cb").forEach((cb) => {
    if (cb.checked) orphan_tags.push(cb.getAttribute("data-tag"));
  });
  const manual_areas = {};
  document.querySelectorAll("#manual-list .item").forEach((el) => {
    const floor = el.getAttribute("data-floor");
    const v = el.querySelector(".man-area").value.trim();
    if (v) manual_areas[floor] = v;
  });
  return { thickness, tag_corrections, slab_bindings, unbound_estimates, orphan_tags, manual_areas };
}

$("btn-back").addEventListener("click", () => {
  show("slab-card-upload");
  hide("slab-card-review");
});

$("btn-finalize").addEventListener("click", async () => {
  clearErr("finalize-err");
  const btn = $("btn-finalize");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>Generating…';
  try {
    const res = await fetch("/api/slab/finalize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: SLAB.jobId, confirmations: collectConfirmations() }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Finalize failed");
    const s = data.summary;
    $("final-stats").innerHTML = statBlocks([
      ["Floors", s.floors_detected],
      ["Slabs (bound)", `${s.slabs_total} (${s.slabs_bound})`],
      ["Concrete m³", s.total_concrete_m3],
      ["Shuttering m²", s.total_shuttering_m2],
    ]);
    $("slab-download-link").href = data.download_url;
    show("slab-card-done");
    hide("slab-card-review");
  } catch (e) {
    showErr("finalize-err", e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate Excel";
  }
});

$("btn-restart-slab").addEventListener("click", () => {
  SLAB = { file: null, jobId: null, analysis: null };
  $("slab-drop-text").innerHTML = 'Drag a <b>.dxf</b> here, or <b>click to browse</b>';
  $("btn-analyze").disabled = true;
  $("slab-file").value = "";
  show("slab-card-upload");
  hide("slab-card-done");
});

// ---- Beam: upload + estimate ------------------------------------------------
setupDrop("beam-drop", "beam-file", "beam-drop-text", "btn-beam-estimate", (f) => {
  BEAM.file = f;
});

function beamForm() {
  const fd = new FormData();
  fd.append("dxf", BEAM.file);
  fd.append("use_llm", $("beam_use_llm").checked);
  fd.append("default_breadth_mm", $("default_breadth_mm").value || "200");
  fd.append("default_depth_mm", $("default_depth_mm").value || "600");
  return fd;
}

$("btn-beam-estimate").addEventListener("click", async () => {
  clearErr("beam-estimate-err");
  const btn = $("btn-beam-estimate");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>Estimating…';
  try {
    const res = await fetch("/api/beam/estimate", { method: "POST", body: beamForm() });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Estimation failed");
    BEAM.jobId = data.job_id;
    renderBeamResult(data.summary);
    $("beam-download-link").href = data.download_url;
    show("beam-card-done");
    hide("beam-card-upload");
  } catch (e) {
    showErr("beam-estimate-err", e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Estimate";
  }
});

function renderBeamResult(s) {
  const llm = s.llm || {};
  const asm = s.assumptions || llm.slab_thickness_info ? (s.assumptions || {}) : {};
  const stInfo = asm.slab_thickness || llm.slab_thickness_info;
  const stats = [
    ["Beams", s.beams_detected],
    ["Concrete m³", s.total_concrete_m3],
    ["Shuttering m²", s.total_shuttering_m2],
  ];
  if (s.review_items != null) stats.push(["Review items", s.review_items]);
  if (s.llm_review_items != null && s.llm_review_items > 0) {
    stats.push(["LLM assumptions", s.llm_review_items]);
  }
  if (s.excel_sheets && s.excel_sheets.length) {
    stats.push(["Excel sheets", s.excel_sheets.join(", ")]);
  }
  $("beam-final-stats").innerHTML = statBlocks(stats);

  const asmBits = [];
  if (stInfo && stInfo.from_drawing === false) {
    const srcLabel = stInfo.source === "llm" ? "LLM assumed" : "Assumed (default)";
    asmBits.push(`
      <div class="item">
        <div class="hd"><strong>Case 1 — Slab thickness (shuttering deduction)</strong>
          <span class="pill llm">${srcLabel}</span></div>
        <div class="rationale"><b>${stInfo.value_mm} mm</b> — no thickness note on drawing.
        ${stInfo.rationale ? escapeHtml(stInfo.rationale) : ""}</div>
      </div>`);
  } else if (stInfo && stInfo.source === "dxf_note") {
    asmBits.push(`
      <div class="item">
        <div class="hd"><strong>Slab thickness</strong><span class="pill auto">From drawing</span></div>
        <div class="rationale">${stInfo.value_mm} mm read from DXF note.</div>
      </div>`);
  }
  const fixes = asm.section_label_fixes || llm.section_label_fixes || [];
  fixes.forEach((f) => {
    asmBits.push(`
      <div class="item">
        <div class="hd"><strong>Case 2 — Section label corrected</strong>
          <span class="pill llm">Review</span></div>
        <div class="rationale">${escapeHtml(f.raw_label)} → <b>${escapeHtml(f.corrected || "")}</b>
        ${f.rationale ? " — " + escapeHtml(f.rationale) : ""}</div>
      </div>`);
  });
  const ests = asm.section_estimates || llm.section_estimates || [];
  ests.forEach((e) => {
    const bmm = Math.round((e.breadth_m || 0) * 1000);
    const dmm = Math.round((e.depth_m || 0) * 1000);
    asmBits.push(`
      <div class="item">
        <div class="hd"><strong>Case 3 — Section assumed (no valid label)</strong>
          <span class="pill llm">LLM</span></div>
        <div class="rationale">Label ${escapeHtml(e.nearest_label || "—")} → assumed <b>B(${bmm}×${dmm})</b>
        at L=${e.length_m} m${e.rationale ? " — " + escapeHtml(e.rationale) : ""}</div>
      </div>`);
  });
  const asmEl = $("beam-assumptions");
  if (asmBits.length) {
    asmEl.innerHTML = `<h3 style="margin:14px 0 8px;font-size:14px">Assumptions &amp; LLM review</h3>${asmBits.join("")}`;
    show("beam-assumptions");
  } else {
    asmEl.innerHTML = "";
    hide("beam-assumptions");
  }

  const beams = s.beams || [];
  const rows = beams.map((b) => {
    const cls = b.llm_assumption ? ' class="llm-row"' : "";
    const notes = (b.review_flags || []).join("; ");
    return `<tr${cls}>
        <td>${escapeHtml(b.tag)}</td>
        <td class="num">${b.length_m}</td>
        <td class="num">${b.breadth_m}</td>
        <td class="num">${b.depth_m}</td>
        <td class="num">${b.concrete_m3}</td>
        <td class="num">${b.shuttering_m2}</td>
        <td>${b.needs_review ? '<span class="pill warn">Review</span>' : ""}</td>
        <td class="rationale">${escapeHtml(notes)}</td></tr>`;
  }).join("");
  $("beams-table").innerHTML = `<table><thead><tr>
      <th>Tag</th><th class="num">L m</th><th class="num">B m</th>
      <th class="num">D m</th><th class="num">Conc m³</th><th class="num">Shut m²</th>
      <th>Review</th><th>Notes</th>
    </tr></thead><tbody>${rows}</tbody></table>`;
}

$("btn-restart-beam").addEventListener("click", () => {
  BEAM = { file: null, jobId: null };
  $("beam-drop-text").innerHTML = 'Drag a <b>.dxf</b> here, or <b>click to browse</b>';
  $("btn-beam-estimate").disabled = true;
  $("beam-file").value = "";
  $("beam-assumptions").innerHTML = "";
  hide("beam-assumptions");
  show("beam-card-upload");
  hide("beam-card-done");
});

// ---- Shared helpers --------------------------------------------------------
function setupDrop(dropId, fileId, textId, btnId, onFile) {
  const drop = $(dropId);
  const fileInput = $(fileId);
  drop.addEventListener("click", () => fileInput.click());
  ["dragover", "dragenter"].forEach((e) =>
    drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("hl"); })
  );
  ["dragleave", "drop"].forEach((e) =>
    drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.remove("hl"); })
  );
  drop.addEventListener("drop", (ev) => {
    const f = ev.dataTransfer.files[0];
    if (f) setDxfFile(f, textId, btnId, onFile);
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files[0]) setDxfFile(fileInput.files[0], textId, btnId, onFile);
  });
}

function setDxfFile(f, textId, btnId, onFile) {
  if (!f.name.toLowerCase().endsWith(".dxf")) return;
  onFile(f);
  $(textId).innerHTML = `Selected: <b>${escapeHtml(f.name)}</b> (${(f.size / 1048576).toFixed(1)} MB)`;
  $(btnId).disabled = false;
}

function statBlocks(pairs) {
  return pairs.map(([k, v]) =>
    `<div class="stat"><div class="v">${v}</div><div class="k">${k}</div></div>`).join("");
}
function show(id) { $(id).classList.remove("hidden"); }
function hide(id) { $(id).classList.add("hidden"); }
function showErr(id, msg) { $(id).innerHTML = `<div class="err">${escapeHtml(msg)}</div>`; }
function clearErr(id) { $(id).innerHTML = ""; }
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function escapeAttr(s) { return escapeHtml(s).replace(/"/g, "&quot;"); }
