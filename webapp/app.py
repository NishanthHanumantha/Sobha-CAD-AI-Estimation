"""
Combined Flask web tool — slab + beam concrete/shuttering estimation.

Uses SlabVersion6 and BeamVersion6 engines from sibling folders.

Run:  python webapp/app.py    then open http://127.0.0.1:5000
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SLAB_SRC = ROOT / "SlabVersion6" / "src"
_BEAM_SRC = ROOT / "BeamVersion6" / "src"
for p in (_SLAB_SRC, _BEAM_SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from flask import Flask, jsonify, render_template, request, send_file  # noqa: E402

import importlib

import beam_dxf.pipeline as _beam_pipeline  # noqa: E402
from beam_dxf.pipeline import run_beam_report  # noqa: E402
from slab_dxf.web_pipeline import RunOptions, analyze, finalize  # noqa: E402

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024

_WORK_ROOT = ROOT / ".web_jobs"
_WORK_ROOT.mkdir(exist_ok=True)

_JOBS: dict[str, dict] = {}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/slab/llm-status")
def api_slab_llm_status():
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
        out["error"] = "DEEPSEEK_API_KEY not set (repo-root .env)"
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


def _save_dxf_upload() -> tuple[str, Path, Path, dict, str] | tuple[None, str, int]:
    file = request.files.get("dxf")
    if file is None or not file.filename:
        return None, "No DXF file uploaded.", 400
    if not file.filename.lower().endswith(".dxf"):
        return None, "Please upload a .dxf file.", 400

    job_id = uuid.uuid4().hex
    work_dir = _WORK_ROOT / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    dxf_path = work_dir / "input.dxf"
    file.save(dxf_path)
    form = request.form.to_dict()
    return job_id, dxf_path, work_dir, form, file.filename


@app.route("/api/slab/analyze", methods=["POST"])
def api_slab_analyze():
    result = _save_dxf_upload()
    if result[0] is None:
        return jsonify({"error": result[1]}), result[2]

    job_id, dxf_path, work_dir, form, original_name = result
    options = RunOptions.from_form(form)
    try:
        analysis = analyze(dxf_path, options, work_dir)
    except Exception as ex:
        return jsonify({"error": f"{type(ex).__name__}: {ex}"}), 500

    _JOBS[job_id] = {
        "mode": "slab",
        "dxf_path": str(dxf_path),
        "work_dir": str(work_dir),
        "form": form,
        "original_name": original_name,
    }
    return jsonify(
        {
            "job_id": job_id,
            "summary": analysis["summary"],
            "proposals": analysis["proposals"],
            "options": {
                "use_llm": options.use_llm,
                "reconstruct_panels": options.reconstruct_panels,
                "frame_layers": sorted(options.frame_layers) if options.frame_layers else [],
                "snap_tol_mm": options.snap_tol_mm,
                "default_thickness_mm": int(options.default_thickness_m * 1000),
            },
        }
    )


@app.route("/api/slab/finalize", methods=["POST"])
def api_slab_finalize():
    payload = request.get_json(silent=True) or {}
    job_id = payload.get("job_id")
    job = _JOBS.get(job_id)
    if job is None or job.get("mode") != "slab":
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


@app.route("/api/beam/llm-status")
def api_beam_llm_status():
    from beam_dxf import deepseek_client as ds

    import time

    out = {
        "configured": ds.is_configured(),
        "model": ds.model_name(),
        "api_ok": False,
        "latency_s": None,
        "error": None,
    }
    if not out["configured"]:
        out["error"] = "DEEPSEEK_API_KEY not set (repo-root .env)"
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


def _truthy_form(v) -> bool:
    return str(v).lower() in ("1", "true", "on", "yes")


def _run_beam_report_live(*args, **kwargs):
    """Reload beam modules so code edits apply without restarting Flask."""
    import beam_dxf.assumptions
    import beam_dxf.beam_extract
    import beam_dxf.beam_llm
    import beam_dxf.report
    import beam_dxf.review

    importlib.reload(beam_dxf.assumptions)
    importlib.reload(beam_dxf.beam_llm)
    importlib.reload(beam_dxf.beam_extract)
    importlib.reload(beam_dxf.review)
    importlib.reload(beam_dxf.report)
    importlib.reload(_beam_pipeline)
    return _beam_pipeline.run_beam_report(*args, **kwargs)


@app.route("/api/beam/estimate", methods=["POST"])
def api_beam_estimate():
    result = _save_dxf_upload()
    if result[0] is None:
        return jsonify({"error": result[1]}), result[2]

    job_id, dxf_path, work_dir, form, original_name = result
    try:
        breadth = float(form.get("default_breadth_mm") or 200) / 1000.0
    except (TypeError, ValueError):
        breadth = 0.2
    try:
        depth = float(form.get("default_depth_mm") or 600) / 1000.0
    except (TypeError, ValueError):
        depth = 0.6
    use_llm = _truthy_form(form.get("use_llm", False))

    out_name = Path(original_name).stem + "_estimate.xlsx"
    output_xlsx = work_dir / out_name
    try:
        summary = _run_beam_report_live(
            dxf_path,
            output_xlsx,
            default_breadth_m=breadth,
            default_depth_m=depth,
            use_llm=use_llm,
        )
    except Exception as ex:
        return jsonify({"error": f"{type(ex).__name__}: {ex}"}), 500

    _JOBS[job_id] = {
        "mode": "beam",
        "dxf_path": str(dxf_path),
        "work_dir": str(work_dir),
        "form": form,
        "original_name": original_name,
        "output_xlsx": str(output_xlsx),
        "output_name": out_name,
    }
    return jsonify(
        {
            "job_id": job_id,
            "summary": summary,
            "download_url": f"/api/download/{job_id}",
            "options": {"use_llm": use_llm},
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
        download_name=job.get("output_name", "estimate.xlsx"),
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=False)
