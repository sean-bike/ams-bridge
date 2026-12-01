import shutil
import subprocess
from hashlib import sha256
from html import escape

from .report import ROOT, script_data, write_html
from .rtl_model import build_scopes, elaborate
from .rtl_schematic import PIN_LIMIT, dot_layout, schematic
from .wave_report import read_input, wave_panel


def render(graphs):
    dot = shutil.which("dot")
    if not dot:
        raise ValueError("Graphviz is required for architecture reports. Install it and add dot to PATH.")
    proc = subprocess.run([dot, "-Tplain"], input="\n".join(graphs), capture_output=True, encoding="utf-8")
    if proc.returncode:
        raise ValueError("Graphviz layout failed.\n" + proc.stderr.strip())
    positions = []
    for line in proc.stdout.splitlines():
        if line.startswith("graph "):
            positions.append({})
        elif line.startswith("node "):
            _, name, x, y, _ = line.split(maxsplit=4)
            positions[-1][name] = {"x": 72 * float(x), "y": -72 * float(y)}
    if len(positions) != len(graphs):
        raise ValueError("Graphviz did not return a layout for every module")
    return positions


def tree(scopes, index=0):
    scope = scopes[index]
    name = scope["path"] if scope["parent"] is None else scope["path"].removeprefix(scopes[scope["parent"]]["path"] + ".")
    detail = "" if name == scope["module"] else f" <small class='muted'>{escape(scope['module'])}</small>"
    children = "".join(tree(scopes, child["index"]) for child in scope["children"])
    return f'<li><a href="#s{index}">{escape(name)}{detail}</a>' + (f"<ul>{children}</ul>" if children else "") + "</li>"


def write_report(args, *, elaborated=None, job_wave=None):
    compilation, root, source, warnings = elaborated if elaborated is not None else elaborate(args)
    scopes = build_scopes(root, source)
    graphs = [schematic(scope, scopes) for scope in scopes]
    sources = {f"{scope['module']}@{scope['location']}": scope.pop("source") for scope in scopes}
    positions = render([dot_layout(model) for model in graphs])
    for model, points in zip(graphs, positions):
        for symbol in model["symbols"]:
            symbol["position"] = points[symbol["id"]]
    data = script_data(graphs)
    identity = sha256(data.encode()).hexdigest()[:20]
    diagnostics = f"<details class='muted warning'><summary>Slang diagnostics</summary><pre class='scroll'>{escape(warnings)}</pre></details>" if warnings else ""
    if job_wave is None:
        result, wave_source = read_input(args) if args.result or args.job or args.raw else (None, "")
        wave_body, wave_scripts = wave_panel(result, wave_source, signals=args.signal,
                                            source_id=args.source, integrated=True)
        provenance, coverage_legend = "", ""
    else:
        job_identity = job_wave["job"]
        wave_body, wave_scripts = wave_panel(None, "", integrated=True, job_wave=job_wave)
        provenance = (f'<p class="muted">Bridge job <code>{escape(job_identity["run_id"])}</code> · '
                      f'Frozen input SHA-256 <code>{escape(job_identity["input_fingerprint"])}</code></p>')
        coverage_legend = ('<span class="sample-key saved">Saved, no samples loaded</span>'
                           '<span class="sample-key failed">Read failed</span>'
                           '<span class="sample-key unknown">Coverage unknown</span>')
    body = f"""<main>{provenance}
<div class="panel-grid">
  <aside class="tree" aria-label="Instance hierarchy"><h2>Hierarchy</h2><ul>{tree(scopes)}</ul></aside>
  <section class="schematic">
    <h2 id="scope"></h2><p id="source" class="muted"></p>
    <div class="toolbar">
      <button id="smaller" aria-label="Zoom out">−</button><button id="larger" aria-label="Zoom in">+</button><button id="fit">Fit</button>
      <button id="save-html">Save HTML</button><button id="show-wave">Waveforms</button>
      <button id="scope-source">Scope source</button>
      <label><input id="edge-labels" type="checkbox"> Net labels</label>
      <span id="save-status" class="muted" role="status"></span>
    </div>
    <p class="legend"><span>Scalar</span><span class="bus-legend">Bus</span><span class="control-legend">Condition</span><span class="event-legend">Event</span>
      <span class="sample-key recorded">Samples loaded</span><span class="sample-key missing">Unrecorded</span><span class="sample-key partial">Mixed coverage</span>{coverage_legend}</p>
    <svg id="graph" class="graph" aria-label="Module schematic"><g id="viewport"><g id="wires"></g><g id="symbols"></g><g id="bends"></g></g></svg>
    <div class="toolbar canvas-properties">
      <span id="selection-caption" class="muted">Select a module, pin or wire</span>
      <div id="module-settings" class="toolbar" hidden>
        <label>Display label <input id="node-label" type="text" maxlength="72"></label>
        <label>Fill <input id="node-fill" type="color"></label>
        <button id="fold-pins">Expand all pins</button><button id="choose-pins">Choose pins</button>
        <button id="reset-node">Reset module</button><button id="open-instance">Open module</button>
        <button id="module-source">View source</button>
      </div>
      <div id="wire-settings" class="toolbar" hidden>
        <label>Route <select id="wire-route"><option value="orthogonal">Orthogonal</option><option value="polyline">Polyline</option></select></label>
        <button id="add-bend" hidden>Add bend</button><button id="reset-bends" hidden>Reset bends</button>
      </div>
      <button id="plot-selection" hidden>View waveform</button>
      <button id="logic-selection" hidden>Upstream RTL</button>
      <span id="pin-wave-status" class="muted" role="status"></span>
    </div>
    <p id="route-status" class="muted" role="status"></p>
  </section>
</div>
<details id="logic-panel" hidden><summary>Internal RTL</summary>
  <section>
    <div class="toolbar">
      <label>Signal <select id="logic-signal"></select></label>
      <button id="logic-back" disabled>Back</button>
    </div>
    <div id="logic-drivers" aria-live="polite"></div>
  </section>
</details>
{wave_body}
<details id="port-details"><summary>Port connections</summary><section>
  <input type="search" id="filter" placeholder="Filter ports or signals" aria-label="Filter ports or signals">
  <div class="scroll"><table><thead><tr><th>Instance</th><th>Port</th><th>Direction</th><th>Connection</th><th>Read from</th><th>Write to</th></tr></thead>
    <tbody id="rows"></tbody></table></div>
</section></details>
{diagnostics}</main>
<dialog id="source-dialog" aria-labelledby="source-title">
  <div class="toolbar source-toolbar">
    <div><h2 id="source-title">Module source</h2><div id="source-location" class="muted"></div></div>
    <form method="dialog"><button>Close</button></form>
  </div>
  <div class="toolbar source-find">
    <label>Find in module <input id="source-query" type="search" placeholder="Find text"></label>
    <button id="source-prev" type="button" aria-label="Previous match" disabled>↑</button>
    <button id="source-next" type="button" aria-label="Next match" disabled>↓</button>
    <span id="source-count" class="muted" role="status"></span>
    <label><input id="source-case" type="checkbox"> Match case</label>
  </div>
  <pre id="source-code" tabindex="0"></pre>
</dialog>
<dialog id="pin-dialog" aria-labelledby="pin-title">
  <h2 id="pin-title">Visible pins</h2>
  <p class="muted">Unchecked pins are folded into a summary pin.</p>
  <div class="toolbar">
    <button id="pin-all" type="button">Select all</button><button id="pin-none" type="button">Clear selection</button>
    <span id="pin-count" class="muted" role="status"></span>
  </div>
  <div id="pin-choices"></div>
  <div class="toolbar pin-actions">
    <button id="pin-defaults" type="button">Restore defaults</button>
    <form method="dialog" class="toolbar"><button>Cancel</button><button id="pin-apply" type="button">Apply</button></form>
  </div>
</dialog>"""
    canvas = (ROOT / "rtl_canvas.js").read_text(encoding="utf-8")
    router = (ROOT / "wire_router.js").read_text(encoding="utf-8")
    source_viewer = (ROOT / "source_view.js").read_text(encoding="utf-8")
    script = (ROOT / "rtl_view.js").read_text(encoding="utf-8")
    scripts = (f'<script id="rtl-data" type="application/json">{script_data(scopes)}</script>'
               f'<script id="source-data" type="application/json">{script_data(sources)}</script>'
               f'<script id="graph-data" type="application/json" data-identity="{identity}" data-pin-limit="{PIN_LIMIT}">{data}</script>'
               '<script id="layout-data" type="application/json">{}</script>'
               f'<script id="wave-root-data" type="application/json">{script_data(args.wave_root)}</script>'
               f"{wave_scripts}<script>{router}</script><script>{canvas}</script>"
               f"<script>{source_viewer}</script><script>{script}</script>")
    write_html(args.output, "RTL architecture", f"{args.top} · {len(scopes)} elaborated instances", body, scripts)
