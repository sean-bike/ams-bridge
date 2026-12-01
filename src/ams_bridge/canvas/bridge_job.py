"""Bind an offline report to an existing AMS Bridge archive."""
import json
import re
from pathlib import Path

from ams_bridge import BridgeError, read_results, verify_prepared, waveforms
from ams_bridge.job_records import load_job
from ams_bridge.waveforms import current_result, query_spec

from . import rtl_report
from .wave_report import get_curves


def strings(value):
    return isinstance(value, list) and all(isinstance(s, str) and s.strip() for s in value)


def frozen_view(args, manifest, prepared):
    view = json.loads(args.view.read_text(encoding="utf-8-sig"))
    if not isinstance(view, dict):
        raise ValueError("view must be a JSON object")
    unknown = view.keys() - {"files", "top", "includes", "defines", "parameters", "wave_root", "aliases"}
    if unknown:
        raise ValueError("unknown view fields: " + ", ".join(sorted(unknown)))
    files, top = view.get("files"), view.get("top")
    if not strings(files) or not files or not isinstance(top, str) or not top.strip():
        raise ValueError("view requires nonempty files and top")
    for field in ("includes", "defines", "parameters"):
        if not strings(view.get(field, [])):
            raise ValueError(f"view {field} must be a list of strings")
    aliases = view.get("aliases", {})
    wave_root = view.get("wave_root", "")
    if (not isinstance(wave_root, str) or not isinstance(aliases, dict) or
            any(not name.startswith(top + ".") or not isinstance(probe, str) or not probe.strip()
                for name, probe in aliases.items())):
        raise ValueError("view requires a string wave_root and aliases from full RTL names to full probe names")
    inputs = prepared / "inputs"
    frozen = {(inputs / f["path"]).resolve() for f in manifest["files"]}
    args.files = [(inputs / name).resolve() for name in files]
    args.includes = [(inputs / name).resolve() for name in view.get("includes", [])]
    for path in args.files:
        if not path.is_relative_to(inputs) or path not in frozen:
            raise ValueError(f"source is outside the frozen input manifest: {path}")
    for path in args.includes:
        if not path.is_relative_to(inputs) or not path.is_dir():
            raise ValueError(f"include path is outside the frozen input directories or missing: {path}")
    args.top, args.wave_root = top, wave_root
    args.defines, args.parameters = view.get("defines", []), view.get("parameters", [])
    return frozen, aliases


def verify_buffers(source, frozen):
    for buffer in source.getAllBuffers():
        kind = source.getBufferKind(buffer).name
        if kind not in ("DesignFile", "IncludeFile"):
            continue
        path = source.getFullPath(buffer)
        # Slang represents command-line parameter expressions as virtual design buffers.
        if kind == "DesignFile" and re.fullmatch(r"<unnamed_buffer\d+>", str(path)):
            continue
        if path.resolve() not in frozen:
            raise ValueError(f"Slang loaded a source outside the frozen input manifest: {path}")


def archive_status(directory, handle):
    if not (directory / "result.json").exists():
        return "unknown"
    result, _ = current_result(directory, handle)
    state = result["execution"]["state"]
    if state == "completed":
        return result["solver"]["status"]
    return state


def read_job_waves(handle, request, directory, query):
    declarations = request["prepared"]["case"].get("waveforms", [])
    diagnostics = []
    saved, complete, failed_reads, empty = set(), set(), set(), set()
    try:
        result = waveforms(handle, query) if query else read_results(handle)
    except (BridgeError, OSError) as exc:
        result = {"data": {"status": "failed"}, "errors": [
            {"code": getattr(exc, "code", "local_io"), "message": str(exc)}]}
        for source in ([query] if query else declarations):
            failed_reads.update(source.get("signals", []))
    data = result.get("data", {})
    readings = data.get("sources", []) if "data" in result else [result]
    for reading in readings:
        q = reading["request"]
        types = reading.get("conversion", {}).get("signal_types")
        if reading.get("detected_format") == "psfxl" and types is not None:
            saved.update(types)
            complete.add((q["artifact"], q["analysis"]))
        for signal in reading.get("signal_metadata", []):
            saved.add(signal["name"])
            if signal.get("source_point_count") == 0:
                empty.add(signal["name"])
        for signal in reading.get("signals", []):
            if signal.get("points") == []:
                empty.add(signal["name"])
    by_id = {d["id"]: d for d in declarations}
    for issue in data.get("missing", []) + result.get("errors", []):
        code = issue.get("code")
        if "signal" in issue:
            if code == "empty_waveform":
                empty.add(issue["signal"])
            elif code != "missing_signal":
                failed_reads.add(issue["signal"])
        elif issue.get("id") in by_id and issue.get("stage") == "data":
            failed_reads.update(by_id[issue["id"]].get("signals", []))

    sources = {(d["artifact"], d["analysis"]): d for d in declarations}
    if query:
        key = (query["artifact"], query["analysis"])
        fmt = result.get("detected_format", query["format"])
        if fmt != "auto" or key not in sources:
            sources[key] = {**query, "format": fmt}
    for key, source in sources.items():
        if source["format"] != "vcd":
            continue
        inventory_query = {k: source[k] for k in ("artifact", "analysis", "format", "limits", "diagnostic") if k in source}
        try:
            listing = waveforms(handle, {**inventory_query, "operation": "signals"})
        except (BridgeError, OSError) as exc:
            diagnostics.append(f"{key[0]} inventory: {exc}")
            continue
        complete.add(key)
        for signal in listing["signals"]:
            saved.add(signal["name"])
            if signal["point_count"] == 0:
                empty.add(signal["name"])

    curves, status, errors = get_curves(result, allow_empty=True)
    if not any(s.startswith("Simulation: ") and s != "Simulation: unknown" for s in status):
        status = [s for s in status if not s.startswith("Simulation: ")]
        try:
            status.insert(0, f"Simulation: {archive_status(directory, handle)}")
        except (BridgeError, OSError) as exc:
            status.insert(0, "Simulation: unknown")
            diagnostics.append(f"Archived simulation status: {exc}")
    diagnostics += [f"{w.get('code', 'warning')}: {w['message']}" for w in result.get("warnings", [])]
    if not any(c["points"] for c in curves):
        status.append("No waveform samples loaded")
    coverage = {"saved": sorted(saved), "empty": sorted(empty), "failed": sorted(failed_reads),
                "complete": bool(sources) and complete >= sources.keys()}
    return curves, status, errors + diagnostics, coverage


def write_report(args):
    try:
        handle, request, directory = load_job(args.job)
        prepared = Path(request["prepared_directory"]).resolve()
        manifest = verify_prepared(prepared)
        if manifest["fingerprint"] != handle["input_fingerprint"]:
            raise ValueError("frozen inputs do not belong to this bridge job")
        frozen, aliases = frozen_view(args, manifest, prepared)
        query = None
        if args.request:
            query = query_spec(json.loads(args.request.read_text(encoding="utf-8-sig")))
            if query["operation"] != "read":
                raise ValueError("use a bridge waveforms request with operation=read")
        elaborated = rtl_report.elaborate(args)
        verify_buffers(elaborated[2], frozen)
        curves, status, errors, coverage = read_job_waves(handle, request, directory, query)
    except BridgeError as exc:
        raise ValueError(str(exc)) from exc
    if args.output is None:
        args.output = Path("runs/canvas") / (handle["run_id"] + ".html")
    identity = {k: handle[k] for k in ("run_id", "input_fingerprint")}
    job_wave = {"curves": curves, "status": status, "errors": errors, "coverage": coverage,
                "aliases": aliases, "job": identity}
    rtl_report.write_report(args, elaborated=elaborated, job_wave=job_wave)
