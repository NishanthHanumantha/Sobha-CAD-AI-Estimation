"""
Flask web tool for DXF-only slab concrete/shuttering estimation.

Flow (matches the request): the user uploads a DXF, the tool runs an LLM-assisted
analysis and shows every assumption it wants to make (per-floor thickness,
mistyped-tag fixes, floors with no tags), the user confirms / edits / types the
correct data, and finally downloads the Excel take-off.

Everything from the latest pipeline is wired in: framing-line panel
reconstruction (shapely), endpoint snapping, custom frame layers, per-floor
thickness, NOTE-block title filtering, and the DeepSeek use-cases (tag fix,
thickness assumption, manual area) - all behind a confidence + confirmation gate.

Run:  python webapp/app.py    then open http://127.0.0.1:5000
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

# Make the slab_dxf package importable when run directly.
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from flask import Flask, jsonify, render_template, request, send_file  # noqa: E402

from slab_dxf.web_pipeline import RunOptions, analyze, finalize  # noqa: E402

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024  # DXFs can be large

# Kept OUTSIDE the webapp/ tree so writing job files never trips a dev reload.
_WORK_ROOT = Path(__file__).resolve().parent.parent / ".web_jobs"
_WORK_ROOT.mkdir(exist_ok=True)

# In-memory job registry (local single-user tool). job_id -> metadata.
_JOBS: dict[str, dict] = {}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/llm-status")
def api_llm_status():
    """Demo: confirm DeepSeek key + live API in one request."""
    from slab_dxf import deepseek_client as ds

    import time

    out = {
        "configured": ds.is_configured(),
        "model": ds.model_name(),
        "unbound_model": ds.model_name_unbound(),
        "api_ok": False,
        "latency_s": None,
        "error": None,
    }
    if not out["configured"]:
        out["error"] = "DEEPSEEK_API_KEY not set (SlabVersion6/.env or repo-root .env)"
        return jsonify(out)
    t0 = time.perf_counter()
    try:
        ds._call_deepseek(
            [{"role": "user", "content": 'Reply JSON only: {"ok": true}'}],
            max_tokens=24,
            timeout_s=20,
            max_retries=1,
        )
        out["api_ok"] = True
        out["latency_s"] = round(time.perf_counter() - t0, 2)
    except Exception as ex:
        out["error"] = str(ex)
    return jsonify(out)


@app.route("/api/analyze", methods=["POST"])
def api_analyze():
    file = request.files.get("dxf")
    if file is None or not file.filename:
        return jsonify({"error": "No DXF file uploaded."}), 400
    if not file.filename.lower().endswith(".dxf"):
        return jsonify({"error": "Please upload a .dxf file."}), 400

    job_id = uuid.uuid4().hex
    work_dir = _WORK_ROOT / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    dxf_path = work_dir / "input.dxf"
    file.save(dxf_path)

    form = request.form.to_dict()
    options = RunOptions.from_form(form)
    try:
        result = analyze(dxf_path, options, work_dir)
    except Exception as ex:  # surface a clean message to the UI
        return jsonify({"error": f"{type(ex).__name__}: {ex}"}), 500

    _JOBS[job_id] = {
        "dxf_path": str(dxf_path),
        "work_dir": str(work_dir),
        "form": form,
        "original_name": file.filename,
    }
    return jsonify(
        {
            "job_id": job_id,
            "summary": result["summary"],
            "proposals": result["proposals"],
            "options": {
                "use_llm": options.use_llm,
                "reconstruct_panels": options.reconstruct_panels,
                "frame_layers": sorted(options.frame_layers) if options.frame_layers else [],
                "snap_tol_mm": options.snap_tol_mm,
                "default_thickness_mm": int(options.default_thickness_m * 1000),
            },
        }
    )


@app.route("/api/finalize", methods=["POST"])
def api_finalize():
    payload = request.get_json(silent=True) or {}
    job_id = payload.get("job_id")
    job = _JOBS.get(job_id)
    if job is None:
        return jsonify({"error": "Unknown or expired job. Please re-analyze."}), 404

    confirmations = payload.get("confirmations") or {}
    options = RunOptions.from_form(job["form"])
    out_name = Path(job["original_name"]).stem + "_estimate.xlsx"
    output_xlsx = Path(job["work_dir"]) / out_name
    try:
        summary = finalize(Path(job["dxf_path"]), options, confirmations, output_xlsx)
    except Exception as ex:
        return jsonify({"error": f"{type(ex).__name__}: {ex}"}), 500

    job["output_xlsx"] = str(output_xlsx)
    job["output_name"] = out_name
    return jsonify(
        {
            "job_id": job_id,
            "summary": summary,
            "download_url": f"/api/download/{job_id}",
        }
    )


@app.route("/api/download/<job_id>")
def api_download(job_id: str):
    job = _JOBS.get(job_id)
    if job is None or not job.get("output_xlsx"):
        return jsonify({"error": "No output available for this job."}), 404
    return send_file(
        job["output_xlsx"],
        as_attachment=True,
        download_name=job.get("output_name", "slab_estimate.xlsx"),
    )


if __name__ == "__main__":
    # Reloader is off on purpose: it would restart on job-file writes and drop
    # the in-memory job registry between analyze and finalize.
    app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=False)
