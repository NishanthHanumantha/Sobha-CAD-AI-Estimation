"use strict";

const $ = (id) => document.getElementById(id);
let STATE = { file: null, jobId: null, analysis: null };

// ---- Step 1: upload + options ----------------------------------------------
const drop = $("drop");
const fileInput = $("file");

drop.addEventListener("click", () => fileInput.click());
["dragover", "dragenter"].forEach((e) =>
  drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("hl"); })
);
["dragleave", "drop"].forEach((e) =>
  drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.remove("hl"); })
);
drop.addEventListener("drop", (ev) => {
  const f = ev.dataTransfer.files[0];
  if (f) setFile(f);
});
fileInput.addEventListener("change", () => {
  if (fileInput.files[0]) setFile(fileInput.files[0]);
});

function setFile(f) {
  if (!f.name.toLowerCase().endsWith(".dxf")) {
    showErr("analyze-err", "Please choose a .dxf file.");
    return;
  }
  STATE.file = f;
  $("drop-text").innerHTML = `Selected: <b>${escapeHtml(f.name)}</b> (${(f.size / 1048576).toFixed(1)} MB)`;
  $("btn-analyze").disabled = false;
  clearErr("analyze-err");
}

function optionsForm() {
  const fd = new FormData();
  fd.append("dxf", STATE.file);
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
    const res = await fetch("/api/analyze", { method: "POST", body: optionsForm() });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Analysis failed");
    STATE.jobId = data.job_id;
    STATE.analysis = data;
    renderReview(data);
    show("card-review");
    hide("card-upload");
  } catch (e) {
    showErr("analyze-err", e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Analyze";
  }
});

// ---- Step 2: review --------------------------------------------------------
function renderReview(data) {
  const s = data.summary;
  $("prelim-stats").innerHTML = statBlocks([
    ["Floors", s.floors_detected],
    ["Slabs (bound)", `${s.slabs_total} (${s.slabs_bound})`],
    ["Concrete m³", s.total_concrete_m3],
    ["Shuttering m²", s.total_shuttering_m2],
  ]);

  // floor preview table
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

  // thickness assumptions
  const thk = data.proposals.thickness || [];
  $("thk-list").innerHTML = thk.map((t, i) => {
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

  // tag corrections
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

  // unbound slab bindings (LLM, 8–15 m — needs review)
  const binds = data.proposals.slab_bindings || [];
  $("binding-list").innerHTML = binds.map((b) => {
        const conf = b.confidence != null ? `${Math.round(b.confidence * 100)}%` : "—";
        const dist = b.distance_m != null ? `${b.distance_m} m` : "—";
        const cand = (b.candidates || [])
          .map((c) => `${c.id}: ${c.distance_m} m, ${c.area_m2} m²`)
          .join(" · ");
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
          ${cand ? `<div class="rationale">Candidates: ${escapeHtml(cand)}</div>` : ""}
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
              <label>Panel <b>${escapeHtml(tag)}</b> — run LLM tag naming on finalize</label>
            </div>
            <span class="pill warn">missing tag</span>
            <span class="muted">conf ${conf}${o.area_m2 != null ? ` · ${o.area_m2} m²` : ""}</span>
          </div>
          <div class="rationale">${escapeHtml(o.rationale || "")}</div>
        </div>`;
      }).join("");
  orphans.length ? show("section-orphans") : hide("section-orphans");

  const unbound = data.proposals.unbound_estimates || [];
  $("unbound-list").innerHTML = unbound.map((u) => {
        const conf = u.confidence != null ? `${Math.round(u.confidence * 100)}%` : "—";
        const dims = u.formula === "RECT" && u.length_m && u.breadth_m
          ? `${u.length_m} × ${u.breadth_m} m`
          : u.area_m2 != null ? `${u.area_m2} m²` : "—";
        return `<div class="item">
          <div class="hd">
            <div class="check" style="margin:0">
              <input type="checkbox" class="unbound-cb" data-tag="${escapeAttr(u.tag)}" checked />
              <label>Estimate <b>${escapeHtml(u.tag)}</b> (${escapeHtml(u.source || "llm")})</label>
            </div>
            <span class="pill warn">needs review</span>
            <span class="muted">conf ${conf} · ${escapeHtml(dims)}</span>
          </div>
          <div class="rationale">${escapeHtml(u.rationale || "")}</div>
        </div>`;
      }).join("");
  unbound.length ? show("section-unbound") : hide("section-unbound");

  // manual floors
  const man = data.proposals.manual_floors || [];
  $("manual-list").innerHTML = man.map((m) => `<div class="item" data-floor="${escapeAttr(m.floor)}">
        <div class="hd"><b>${escapeHtml(m.floor)}</b>
          <span class="muted">detected ${m.detected_area_m2} m² in ${m.outlines} outline(s)</span></div>
        ${m.guidance ? `<div class="rationale">${escapeHtml(m.guidance)}</div>` : ""}
        <input class="area-input man-area" type="text"
          placeholder="Enter area: total m² (e.g. 120) and/or panels LxB (e.g. 10x12, 8x6). Blank = keep detected." />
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

$("btn-back").addEventListener("click", () => { show("card-upload"); hide("card-review"); });

$("btn-finalize").addEventListener("click", async () => {
  clearErr("finalize-err");
  const btn = $("btn-finalize");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>Generating…';
  try {
    const res = await fetch("/api/finalize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: STATE.jobId, confirmations: collectConfirmations() }),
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
    $("download-link").href = data.download_url;
    show("card-done");
    hide("card-review");
  } catch (e) {
    showErr("finalize-err", e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate Excel";
  }
});

$("btn-restart").addEventListener("click", () => {
  STATE = { file: null, jobId: null, analysis: null };
  $("drop-text").innerHTML = 'Drag a <b>.dxf</b> here, or <b>click to browse</b>';
  $("btn-analyze").disabled = true;
  fileInput.value = "";
  show("card-upload"); hide("card-done");
});

// ---- helpers ---------------------------------------------------------------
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
