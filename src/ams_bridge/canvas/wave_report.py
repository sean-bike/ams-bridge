import json
from decimal import Decimal, localcontext

from .report import ROOT, script_data, write_html

SECONDS = {"s": 0, "ms": -3, "us": -6, "ns": -9, "ps": -12, "fs": -15}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)


def read_input(args):
    if args.result:
        if args.request:
            raise ValueError("--request requires --job or --raw")
        return read_json(args.result), str(args.result)

    from ams_bridge import BridgeError, read_results, read_source, waveforms

    # Pass the original numeric types expected by the bridge query validator.
    request = (json.loads(args.request.read_text(encoding="utf-8-sig")) if args.request
               else {"operation": "read", "analysis": "tran"})
    if not isinstance(request, dict) or request.get("operation") != "read":
        raise ValueError("use a bridge waveforms request with operation=read")
    if args.signal and not request.get("signals"):
        request["signals"] = list(dict.fromkeys(args.signal))
    try:
        if args.raw:
            if not request.get("signals"):
                listing = {k: v for k, v in request.items() if k not in ("window", "include_end")}
                signals = read_source(args.raw, {**listing, "operation": "signals"})["signals"]
                request["signals"] = [s["name"] for s in signals]
            return {**read_source(args.raw, request), "request": request}, str(args.raw)
        if args.request:
            return waveforms(args.job, request), args.job
        return read_results(args.job), args.job
    except BridgeError as exc:
        raise ValueError(str(exc)) from exc


def get_curves(result, signals=None, source=None, *, allow_empty=False):
    if not isinstance(result, dict):
        raise ValueError("expected a bridge JSON object")
    status = []
    if "data" in result:
        data = result["data"]
        requests = {s["id"]: s.get("request", {}) for s in data.get("sources", []) if "id" in s}
        curves = [{**c, "request": requests.get(c.get("source_id"), {})}
                  for c in data.get("analog", []) + data.get("digital", [])]
        status.append(f"Simulation: {result.get('simulation', {}).get('status', 'unknown')}")
        status.append(f"Waveforms: {data.get('status', 'unknown')}")
    elif isinstance(result.get("signals"), list):
        request = result.get("request", {})
        source_info = result.get("source")
        source_id = source_info.get("artifact") if isinstance(source_info, dict) else source_info
        analysis = result.get("analysis")
        if isinstance(analysis, dict):
            analysis = analysis.get("name") or request.get("analysis")
        curves = [{"source_id": source_id, "analysis": analysis, "request": request, **s} for s in result["signals"]]
        status.append(f"Waveforms: {result.get('status', 'unknown')}")
        if result.get("final") is False:
            status.append("Results are provisional")
    else:
        raise ValueError("expected bridge run, read-results or waveforms read JSON")

    errors = [f"{e.get('code', 'error')}: {e.get('message', '')}" for e in result.get("errors", [])]
    if not curves and not allow_empty:
        detail = "; ".join(errors) or "save the CLI read-results response or run a waveforms read query"
        raise ValueError(f"No curves in input. {detail}")
    if any("points" not in curve for curve in curves):
        raise ValueError("signal metadata has no samples; use a waveforms read query")
    if source:
        curves = [s for s in curves if s.get("source_id") == source]
        if not curves:
            raise ValueError(f"No curves for source {source!r}")
    if signals:
        missing = [name for name in dict.fromkeys(signals) if not any(c["name"] == name for c in curves)]
        if missing:
            raise ValueError("Signals not present: " + ", ".join(missing))
        curves = [c for name in dict.fromkeys(signals) for c in curves if c["name"] == name]
    return curves, status, errors


def time_factor(curve):
    unit = curve["time_unit"]
    if unit == "tick":
        scale = curve["timescale"]
        return Decimal(scale["magnitude"]).scaleb(SECONDS[scale["unit"]])
    return Decimal(1).scaleb(SECONDS[unit])


def plot_data(curves):
    with localcontext() as ctx:
        ctx.prec = 80
        def point_time(curve, point):
            return Decimal(str(point["time"])) * time_factor(curve)

        def end_time(curve):
            last = point_time(curve, curve["points"][-1])
            if curve["kind"] != "digital" or not curve.get("coverage"):
                return last
            stop = Decimal(str(curve["coverage"][1])) * time_factor(curve)
            request = curve.get("request", {})
            if request.get("window"):
                factor = time_factor(curve) if request.get("time_unit") == "tick" else Decimal(1)
                stop = min(stop, Decimal(str(request["window"][1])) * factor)
            return max(last, stop)

        time_ranges = [(point_time(c, c["points"][0]), end_time(c)) for c in curves if c["points"]]
        start = min((a for a, _ in time_ranges), default=Decimal(0))
        stop = max((b for _, b in time_ranges), default=start)
        extent = stop - start or abs(start)
        unit = next((u for u, power in SECONDS.items() if extent >= Decimal(1).scaleb(power)), "fs")
        scale = Decimal(1).scaleb(SECONDS[unit])
        # Preserve nearby VCD ticks on the plot even when the absolute time is large.
        origin = start if start and (abs(start) > 1000 * (stop - start)) else Decimal(0)
        result = []
        for curve in curves:
            factor = time_factor(curve)
            rows = [[str(p["time"]), str(p["value"]), str(p.get("order", i))]
                    for i, p in enumerate(curve["points"])]
            entry = {k: curve[k] for k in ("name", "kind", "unit", "time_unit", "source_id", "analysis", "width", "range", "timescale") if k in curve}
            entry["coverage"] = [str(t) for t in curve.get("coverage") or []]
            entry["rows"] = rows
            entry["x"] = [float((Decimal(t) * factor - origin) / scale) for t, _, _ in rows]
            if rows and end_time(curve) > point_time(curve, curve["points"][-1]):
                entry["hold"] = float((end_time(curve) - origin) / scale)
            result.append(entry)
    label = f"Time ({unit})" if not origin else f"Time relative to {origin.normalize()} s ({unit})"
    return {"curves": result, "axisLabel": label}


def wave_panel(result, source, *, signals=None, source_id=None, integrated=False, job_wave=None):
    from plotly.offline import get_plotlyjs

    if job_wave is not None:
        data = {**job_wave, **plot_data(job_wave["curves"])}
    elif result is None:
        data = {"curves": [], "axisLabel": "", "source": source}
    else:
        curves, status, errors = get_curves(result, signals, source_id)
        data = {**plot_data(curves), "status": status, "errors": errors, "source": source}
    loader = """
<div class="toolbar">
  <button id="load-wave">Load waveform HTML</button><input id="wave-file" type="file" accept=".html,.htm" hidden>
  <label>Instance path in waveform <input id="wave-root" type="text" placeholder="e.g. tb.dut"></label>
</div>""" if integrated and job_wave is None else ""
    if integrated:
        loader += '<p id="probe-status" class="muted" role="status"></p>'
    title = "<h2>Waveforms</h2>" if integrated else ""
    body = f"""<div id="wave-panel">{title}{loader}
<p id="wave-status" class="muted" role="status"></p><ul id="wave-errors" class="warning" hidden></ul>
<div id="wave-content" class="wave-content" hidden>
<div class="panel-grid">
  <aside><h2>Signals</h2><input id="find" type="search" placeholder="Filter signals" aria-label="Filter signals">
    <div id="signals" class="signal-list"></div></aside>
  <section id="wave-plot-panel"><div id="chart" aria-label="Waveform plot"></div><p id="plot-note" class="muted"></p></section>
</div>
<section id="wave-raw-panel"><h2>Raw samples</h2>
  <div class="toolbar">
    <select id="series" aria-label="Raw sample signal"></select>
    <button id="previous">Previous</button><button id="next">Next</button>
    <span id="page" class="muted"></span><button id="csv">Download CSV</button>
  </div>
  <p id="metadata" class="muted"></p>
  <div class="scroll"><table><thead><tr><th>Time</th><th>Value</th><th>Source order</th></tr></thead><tbody id="samples"></tbody></table></div>
</section></div></div>"""
    script = (ROOT / "wave_view.js").read_text(encoding="utf-8")
    scripts = (f'<script id="wave-data" type="application/json">{script_data(data)}</script>'
               f"<script>{get_plotlyjs()}</script><script>{script}</script>")
    return body, scripts


def write_report(args):
    result, source = read_input(args)
    body, scripts = wave_panel(result, source, signals=args.signal, source_id=args.source)
    write_html(args.output, "AMS waveforms", source, f"<main>{body}</main>", scripts)
