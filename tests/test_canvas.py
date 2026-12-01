import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

if any(importlib.util.find_spec(dep) is None for dep in ("pyslang", "plotly")):
    raise unittest.SkipTest("AMS Canvas extra is not installed")

from ams_bridge.canvas.rtl_model import build_scopes, elaborate
from ams_bridge.canvas.rtl_report import render
from ams_bridge.canvas.rtl_schematic import bit_interval, schematic
from ams_bridge.canvas.wave_report import get_curves, plot_data

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/canvas/stream.sv"


class CanvasTests(unittest.TestCase):
    def test_generate_bindings_and_flow(self):
        args = SimpleNamespace(files=[EXAMPLE], top="stream_top", includes=[], defines=[], parameters=["LANES=3"])
        compilation, root, source, _ = elaborate(args)
        scopes = build_scopes(root, source)
        self.assertEqual([s["path"] for s in scopes], ["stream_top", *[f"stream_top.lane[{i}].u_lane" for i in range(3)]])
        first_a, second_a = [next(p for p in child["ports"] if p["port"] == "a") for child in scopes[0]["children"][:2]]
        self.assertEqual(first_a["resolved"], "a[0+:4]")
        self.assertEqual(second_a["resolved"], "a[4+:4]")
        q = next(p for p in scopes[0]["children"][0]["ports"] if p["port"] == "q")
        self.assertEqual(q["writes"], ["stream_top.q"])
        self.assertEqual(q["reads"], [])
        flow = scopes[1]["processes"][0]
        path = scopes[1]["path"]
        self.assertEqual(flow["reads"], [f"{path}.a", f"{path}.b"])
        self.assertEqual(flow["controls"], [f"{path}.en", f"{path}.rst_n", f"{path}.sel"])
        self.assertEqual(flow["events"], [(f"{path}.clk", "posedge"), (f"{path}.rst_n", "negedge")])
        self.assertEqual(flow["writes"], [f"{path}.q"])
        lane = scopes[1]
        self.assertTrue(lane["source"]["exact"])
        self.assertTrue(lane["source"]["text"].startswith("module stream_lane"))
        self.assertTrue(lane["source"]["text"].rstrip().endswith("endmodule"))
        assignment = next(d for d in lane["drivers"][f"{path}.q"] if d["mux"])
        self.assertEqual(assignment["kind"], "register update")
        self.assertEqual(assignment["mux"], {"condition": "sel", "true": "a", "false": "b"})
        self.assertEqual(assignment["controls"], [f"{path}.en", f"{path}.rst_n", f"{path}.sel"])
        self.assertEqual(assignment["events"], flow["events"])
        self.assertIn("else if (en)", lane["source"]["text"].splitlines()[assignment["line"] - lane["source"]["line"]])
        diagram = schematic(scopes[0], scopes)
        instance = next(s for s in diagram["symbols"] if s["href"] == "#s1")
        pins = {p["label"]: p for p in instance["pins"]}
        self.assertEqual(pins["a[3:0]"]["side"], "left")
        self.assertEqual(pins["q[3:0]"]["side"], "right")
        self.assertEqual(pins["a[3:0]"]["width"], 4)
        self.assertTrue(any(w["target"] == pins["a[3:0]"]["id"] and w["width"] == 12 for w in diagram["wires"]))
        self.assertTrue(any(w["target"] == pins["clk"]["id"] and w["role"] == "event" for w in diagram["wires"]))
        self.assertEqual(bit_interval("a[4+:4]", "stream_top.a"), (4, 7))

    @unittest.skipUnless(shutil.which("dot"), "Graphviz is not installed")
    def test_graphviz_layouts_multiple_scopes(self):
        graphs = ['digraph { "s0" -> "s1" }', 'digraph { "s2" }']
        first, second = render(graphs)
        self.assertEqual(first.keys(), {"s0", "s1"})
        self.assertEqual(second.keys(), {"s2"})
        self.assertLess(first["s0"]["y"], first["s1"]["y"])

    def test_missing_hdl_dependency_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "missing.v"
            source.write_text("module top; missing u(); endmodule\n", encoding="utf-8")
            args = SimpleNamespace(files=[source], top="top", includes=[], defines=[], parameters=[])
            with self.assertRaisesRegex(ValueError, "unknown module 'missing'"):
                elaborate(args)

    def test_disjoint_static_slices_do_not_share_a_wire(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "slices.sv"
            source.write_text("""
module src(output wire [3:0] q); assign q = '0; endmodule
module dst(input wire [3:0] d); endmodule
module top;
  wire [7:0] bus;
  src u_src(bus[3:0]);
  dst lower(bus[3:0]), upper(bus[7:4]);
endmodule
""", encoding="utf-8")
            args = SimpleNamespace(files=[source], top="top", includes=[], defines=[], parameters=[])
            compilation, root, manager, _ = elaborate(args)
            scopes = build_scopes(root, manager)
            diagram = schematic(scopes[0], scopes)
            targets = {p["id"]: p["name"] for m in diagram["symbols"] for p in m["pins"]}
            self.assertEqual([targets[w["target"]] for w in diagram["wires"]], ["top.lower.d"])

    def test_waveform_response_preserves_order_and_large_ticks(self):
        tick = 2**54
        response = {
            "source": {"artifact": "digital.vcd"}, "analysis": {"name": None},
            "request": {"analysis": "tran", "window": [tick, tick + 3], "time_unit": "tick"},
            "status": "complete", "signals": [{
                "name": "tb.bus", "kind": "digital", "time_unit": "tick", "width": 4,
                "timescale": {"magnitude": 1, "unit": "ps"}, "coverage": [tick, tick + 5],
                "points": [{"time": t, "value": v, "order": i}
                           for i, (t, v) in enumerate([(tick, "10xz"), (tick, "zzzz"), (tick + 1, "0010")])],
            }],
        }
        curves, _, _ = get_curves(response, ["tb.bus"], "digital.vcd")
        entry = plot_data(curves)["curves"][0]
        self.assertEqual(entry["analysis"], "tran")
        self.assertEqual(entry["source_id"], "digital.vcd")
        self.assertEqual(entry["x"], [0.0, 0.0, 1.0])
        self.assertEqual(entry["hold"], 3.0)
        self.assertEqual(entry["rows"], [[str(tick), "10xz", "0"], [str(tick), "zzzz", "1"], [str(tick + 1), "0010", "2"]])

    def test_failed_simulation_keeps_available_curves(self):
        response = {"simulation": {"status": "failed"}, "errors": [{"code": "native", "message": "terminated"}],
                    "data": {"analog": [{"name": "v", "points": []}], "status": "partial"}}
        curves, status, errors = get_curves(response)
        self.assertEqual(curves[0]["name"], "v")
        self.assertIn("Simulation: failed", status)
        self.assertEqual(errors, ["native: terminated"])
