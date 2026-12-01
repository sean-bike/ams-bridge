"""Build a module schematic from elaborated ports and signal bindings."""
import re
from collections import defaultdict

PIN_LIMIT = 6


def bus_label(name, shape):
    if shape.get("range"):
        left, right = shape["range"]
        return f"{name}[{left}:{right}]"
    return f"{name} · {shape['width']}b" if shape.get("width", 1) > 1 else name


def bit_interval(expr, net):
    match = re.fullmatch(r"(.+)\[(-?\d+)(?:(\+:|-:|:)(\d+|-\d+))?\]", expr or "")
    if not match or not (net == match[1] or net.endswith("." + match[1])):
        return None
    a, op, b = int(match[2]), match[3], int(match[4] or 0)
    end = a + b - 1 if op == "+:" else a - b + 1 if op == "-:" else b if op == ":" else a
    return min(a, end), max(a, end)


def schematic(scope, scopes):
    symbols, pins = [], {}
    drivers, readers = defaultdict(list), defaultdict(list)
    path = scope["path"]

    def symbol(key, label, subtitle="", href="", kind="module"):
        item = {"id": key, "label": label, "subtitle": subtitle, "href": href, "kind": kind, "pins": []}
        symbols.append(item)
        return item

    def port(owner, spec, name, reads, writes, *, side=None, expr="", role="data"):
        direction = spec["dir"]
        pin = {"id": f"p{len(pins)}", "owner": owner["id"], "name": name,
               "label": bus_label(spec["name"], spec), "direction": direction,
               "width": spec.get("width", 1), "side": side or ("right" if direction == "output" else "left"),
               "expr": expr, "nets": sorted(set(reads) | set(writes)), "role": role}
        owner["pins"].append(pin)
        pins[pin["id"]] = pin
        for net in reads:
            readers[net].append(pin["id"])
        for net in writes:
            drivers[net].append(pin["id"])

    def dependency_roles(item):
        controls = {n for p in item["processes"] for n in p["controls"]}
        events = {n for p in item["processes"] for n, _ in p["events"]}
        return {**dict.fromkeys(controls, "control"), **dict.fromkeys(events, "event")}

    if not scope["children"]:
        module = symbol("self", scope["path"].rsplit(".", 1)[-1], scope["module"])
        for spec in scope["ports"]:
            port(module, spec, path + "." + spec["name"], spec["nets"], [])
        return {"symbols": symbols, "wires": []}

    for direction, label in (("input", "Inputs"), ("output", "Outputs"), ("inout", "Bidirectional")):
        ports = [p for p in scope["ports"] if (p["dir"] if p["dir"] in ("input", "output") else "inout") == direction]
        if not ports:
            continue
        boundary = symbol(direction, label, kind="boundary")
        for spec in ports:
            nets = spec["nets"]
            port(boundary, spec, path + "." + spec["name"],
                 nets if direction != "input" else [], nets if direction != "output" else [],
                 side="left" if direction == "output" else "right")

    for child in scope["children"]:
        inner = scopes[child["index"]]
        module = symbol(f"s{child['index']}", child["name"], child["module"], f"#s{child['index']}")
        bindings = {p["port"]: p for p in child["ports"]}
        roles = dependency_roles(inner)
        for spec in inner["ports"]:
            binding = bindings.get(spec["name"], {})
            reads, writes = binding.get("reads", []), binding.get("writes", [])
            if spec["dir"] in ("inout", "interface", "ref"):
                reads = writes = sorted(set(reads) | set(writes))
            role = next((roles[n] for n in spec["nets"] if n in roles), "data")
            port(module, spec, inner["path"] + "." + spec["name"], reads, writes,
                 expr=binding.get("resolved") or binding.get("expr", ""), role=role)

    roles = dependency_roles(scope)
    inputs = {n for p in scope["processes"] for n in p["reads"]} | roles.keys()
    outputs = {n for p in scope["processes"] for n in p["writes"]}
    inputs = sorted(inputs & drivers.keys())
    outputs = sorted(outputs & readers.keys())
    if inputs or outputs:
        local = symbol("rtl", "Local RTL", kind="logic")
        for direction, names in (("input", inputs), ("output", outputs)):
            for name in names:
                spec = {"name": name.removeprefix(path + "."), "dir": direction, **scope["nets"].get(name, {})}
                port(local, spec, name, [name] if direction == "input" else [],
                     [name] if direction == "output" else [], role=roles.get(name, "data"))

    wires = []
    seen = set()
    for net in sorted(drivers.keys() & readers.keys()):
        for source in drivers[net]:
            for target in readers[net]:
                a, b = pins[source], pins[target]
                if a["owner"] == b["owner"]:
                    continue
                ident = (net, *sorted((source, target)))
                if ident in seen:
                    continue
                left, right = bit_interval(a["expr"], net), bit_interval(b["expr"], net)
                if left and right and max(left[0], right[0]) > min(left[1], right[1]):
                    continue
                seen.add(ident)
                shape = scope["nets"].get(net, {"width": max(a["width"], b["width"])})
                wires.append({"id": f"w{len(wires)}", "source": source, "target": target, "name": net,
                              "label": bus_label(net.removeprefix(path + "."), shape),
                              "width": shape["width"], "role": b["role"]})
    return {"symbols": symbols, "wires": wires}


def dot_layout(model):
    lines = ["digraph {", "graph [rankdir=LR, ranksep=1.6, nodesep=0.75]",
             "node [shape=box, label=\"\", fixedsize=true]"]
    owners = {}
    for item in model["symbols"]:
        sides = [[p["label"] for p in item["pins"] if p["side"] == side][:PIN_LIMIT] for side in ("left", "right")]
        width = max(156, sum(max((len(label) for label in side), default=0) for side in sides) * 7 + 48,
                    max(len(item["label"]), len(item["subtitle"])) * 7 + 38)
        height = 45 + max(1, *(min(PIN_LIMIT + 1, sum(p["side"] == side for p in item["pins"]))
                                 for side in ("left", "right"))) * 22
        item.update(width=width, height=height)
        lines.append(f'"{item["id"]}" [width={width / 72}, height={height / 72}]')
        owners.update({p["id"]: item["id"] for p in item["pins"]})
    links = {(owners[w["source"]], owners[w["target"]]) for w in model["wires"]}
    lines.extend(f'"{a}" -> "{b}"' for a, b in sorted(links))
    lines.append("}")
    return "\n".join(lines)
