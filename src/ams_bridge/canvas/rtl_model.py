"""Extract module connections and process-level dependencies from Slang's elaborated AST."""
from pyslang import Bag, DiagnosticEngine, SourceManager, SVInt
from pyslang import ast as sv
from pyslang.parsing import PreprocessorOptions
from pyslang.syntax import SyntaxTree


def elaborate(args):
    source = SourceManager()
    preprocessor = PreprocessorOptions()
    preprocessor.additionalIncludePaths = args.includes
    preprocessor.predefines = args.defines
    options = sv.CompilationOptions()
    options.topModules = {args.top}
    options.paramOverrides = args.parameters
    compilation = sv.Compilation(Bag([options]))
    compilation.addSyntaxTree(SyntaxTree.fromFiles([str(p.resolve()) for p in args.files], source, Bag([preprocessor])))
    diagnostics = compilation.getAllDiagnostics()
    errors = [d for d in diagnostics if d.isError()]
    if errors:
        raise ValueError(DiagnosticEngine.reportAll(source, errors).rstrip())
    roots = list(compilation.getRoot().topInstances)
    if len(roots) != 1 or roots[0].name != args.top:
        raise ValueError(f"could not elaborate top {args.top!r}")
    return compilation, roots[0], source, DiagnosticEngine.reportAll(source, diagnostics).strip()


def members(scope):
    for member in scope:
        if isinstance(member, (sv.GenerateBlockSymbol, sv.GenerateBlockArraySymbol, sv.InstanceArraySymbol)):
            if not getattr(member, "isUninstantiated", False):
                yield from members(member)
        else:
            yield member


def location(source, loc):
    loc = source.getFullyExpandedLoc(loc)
    return f"{source.getFileName(loc)}:{source.getLineNumber(loc)}"


def definition_source(definition, source):
    syntax = definition.syntax
    if syntax is None:
        return None
    start, end = (source.getFullyExpandedLoc(loc) for loc in (syntax.sourceRange.start, syntax.sourceRange.end))
    exact = start.buffer == end.buffer and start.offset < end.offset
    if exact:
        buffer = source.getSourceText(start.buffer).encode("utf-8")
        text = buffer[start.offset:end.offset].decode("utf-8")
    else:
        text = str(syntax)
    return {"file": source.getFileName(start), "line": source.getLineNumber(start), "text": text, "exact": exact}


def signal_name(symbol):
    if isinstance(symbol, (sv.NetSymbol, sv.VariableSymbol)):
        return symbol.hierarchicalPath
    return None


def references(node):
    result = set()
    if node is not None:
        def visit(item):
            if isinstance(item, sv.ValueExpressionBase):
                name = signal_name(item.symbol)
                if name:
                    result.add(name)
        node.visit(visit)
    return result


def targets(expr):
    """Return written signals and signals read to address the destination."""
    if isinstance(expr, sv.ValueExpressionBase):
        name = signal_name(expr.symbol)
        return ({name} if name else set()), set()
    if isinstance(expr, sv.ConcatenationExpression):
        writes, reads = set(), set()
        for operand in expr.operands:
            w, r = targets(operand)
            writes.update(w)
            reads.update(r)
        return writes, reads
    if isinstance(expr, sv.MemberAccessExpression):
        return targets(expr.value)
    if isinstance(expr, (sv.ElementSelectExpression, sv.RangeSelectExpression)):
        writes, reads = targets(expr.value)
        selectors = [expr.selector] if isinstance(expr, sv.ElementSelectExpression) else [expr.left, expr.right]
        reads.update(*(references(s) for s in selectors))
        return writes, reads
    if isinstance(expr, sv.ConversionExpression):
        return targets(expr.operand)
    if isinstance(expr, sv.StreamingConcatenationExpression):
        writes, reads = set(), set()
        for stream in expr.streams:
            w, r = targets(stream.operand)
            writes.update(w)
            reads.update(r, references(stream.withExpr))
        return writes, reads
    return set(), references(expr)


def expression_label(expr):
    if isinstance(expr, sv.AssignmentExpression):
        return expression_label(expr.left)
    if isinstance(expr, sv.ConversionExpression) and expr.isImplicit:
        return expression_label(expr.operand)
    if expr.syntax is not None:
        return " ".join(str(expr.syntax).split())
    if isinstance(expr, sv.ValueExpressionBase):
        return expr.symbol.name
    return ""


def resolved_select(expr, instance):
    if isinstance(expr, sv.AssignmentExpression):
        expr = expr.left
    while isinstance(expr, sv.ConversionExpression) and expr.isImplicit:
        expr = expr.operand
    if not isinstance(expr, (sv.ElementSelectExpression, sv.RangeSelectExpression)):
        return ""

    def index(operand):
        result = operand.eval(sv.EvalContext(instance))
        return str(int(result.value)) if result and isinstance(result.value, SVInt) and not result.hasUnknown() else ""

    base = expression_label(expr.value)
    if isinstance(expr, sv.ElementSelectExpression):
        value = index(expr.selector)
    else:
        left, right = index(expr.left), index(expr.right)
        join = {"IndexedUp": "+:", "IndexedDown": "-:"}.get(expr.selectionKind.name, ":")
        value = left + join + right if left and right else ""
    return f"{base}[{value}]" if base and value else ""


def port_direction(port):
    if isinstance(port, sv.InterfacePortSymbol):
        return "interface"
    return {"In": "input", "Out": "output", "InOut": "inout", "Ref": "ref"}[port.direction.name]


def signal_shape(type_):
    type_ = type_.canonicalType
    width = type_.bitWidth if type_.isIntegral else 1
    range_ = type_.fixedRange if type_.isPackedArray and type_.elementType.isScalar else None
    return {"width": width, "range": [range_.left, range_.right] if range_ is not None else None}


def binding(connection, instance):
    port, expr = connection.port, connection.expression
    direction = port_direction(port)
    reads, writes = set(), set()
    label = ""
    if direction == "interface":
        symbol, modport = connection.ifaceConn
        if symbol is not None:
            label = symbol.hierarchicalPath
            if modport is not None:
                label += "." + modport.name
            reads.add(symbol.hierarchicalPath)
    elif expr is not None and not isinstance(expr, sv.EmptyArgumentExpression):
        label = expression_label(expr)
        if direction == "input":
            reads = references(expr)
        elif direction == "output":
            writes, reads = targets(expr.left if isinstance(expr, sv.AssignmentExpression) else expr)
        else:
            writes, reads = targets(expr)
    selected = resolved_select(expr, instance)
    return {"port": port.name, "direction": direction, "expr": label, "resolved": selected if selected != label else "",
            "reads": sorted(reads), "writes": sorted(writes),
            "connected": bool(label or reads or writes or expr is not None and not isinstance(expr, sv.EmptyArgumentExpression))}


def mux_arms(expr):
    while isinstance(expr, sv.ConversionExpression) and expr.isImplicit:
        expr = expr.operand
    if isinstance(expr, sv.ConditionalExpression):
        return {"condition": " && ".join(expression_label(c.expr) for c in expr.conditions),
                "true": expression_label(expr.left), "false": expression_label(expr.right)}
    return None


def assignment_driver(expr, reads, controls, events, source_range, source):
    loc = source.getFullyExpandedLoc(source_range.start)
    edges = sorted(events)
    mux = mux_arms(expr)
    logic = "register update" if any(edge in ("posedge", "negedge", "edge") for _, edge in edges) else (
        "selector" if mux else "combinational")
    return {"kind": logic, "expr": expression_label(expr), "mux": mux,
            "reads": sorted(reads), "controls": sorted(controls), "events": edges,
            "file": source.getFileName(loc), "line": source.getLineNumber(loc)}


def process_flow(node, *, drivers=None, source=None):
    reads, controls, writes = set(), set(), set()
    events = set()
    active_controls, active_events = set(), set()

    def walk(item, guards=(), clocking=()):
        if item is not None:
            nonlocal active_controls, active_events
            before = active_controls, active_events
            active_controls, active_events = active_controls.union(guards), active_events.union(clocking)
            item.visit(visit)
            active_controls, active_events = before

    def timing(item):
        trigger, conditions = set(), set()

        def observe(event):
            if isinstance(event, sv.SignalEventControl):
                label = {"PosEdge": "posedge", "NegEdge": "negedge", "BothEdges": "edge"}.get(event.edge.name, "event")
                trigger.update((name, label) for name in references(event.expr))
                conditions.update(references(event.iffCondition))
                return sv.VisitAction.Skip
        item.visit(observe)
        events.update(trigger)
        controls.update(conditions)
        return conditions, trigger

    def visit(item):
        if isinstance(item, sv.ValueExpressionBase):
            name = signal_name(item.symbol)
            if name:
                reads.add(name)
        elif isinstance(item, sv.AssignmentExpression):
            destinations, addresses = targets(item.left)
            writes.update(destinations)
            reads.update(addresses)
            if item.isCompound:
                reads.update(destinations)
            conditions, trigger = timing(item.timingControl) if item.timingControl is not None else (set(), set())
            if drivers is not None and destinations:
                deps = process_flow(item.right)
                direct_reads = set(deps["reads"]).union(addresses, destinations if item.isCompound else ())
                record = assignment_driver(item.right, direct_reads, active_controls | conditions | set(deps["controls"]),
                                           active_events | trigger, item.sourceRange, source)
                for name in sorted(destinations):
                    drivers.setdefault(name, []).append(record)
            walk(item.right)
            return sv.VisitAction.Skip
        elif isinstance(item, sv.UnaryExpression) and item.op.name.endswith(("Increment", "Decrement")):
            destinations, addresses = targets(item.operand)
            writes.update(destinations)
            reads.update(destinations, addresses)
            if drivers is not None and destinations:
                record = assignment_driver(item, destinations | addresses, active_controls, active_events,
                                           item.sourceRange, source)
                for name in sorted(destinations):
                    drivers.setdefault(name, []).append(record)
            return sv.VisitAction.Skip
        elif isinstance(item, (sv.ConditionalStatement, sv.ConditionalExpression)):
            guards = set().union(*(references(c.expr) for c in item.conditions))
            controls.update(guards)
            if isinstance(item, sv.ConditionalStatement):
                walk(item.ifTrue, guards)
                walk(item.ifFalse, guards)
            else:
                walk(item.left)
                walk(item.right)
            return sv.VisitAction.Skip
        elif isinstance(item, sv.CaseStatement):
            guards = references(item.expr)
            controls.update(guards)
            for case in item.items:
                labels = set().union(*(references(expr) for expr in case.expressions))
                controls.update(labels)
                walk(case.stmt, guards | labels)
            walk(item.defaultCase, guards)
            return sv.VisitAction.Skip
        elif isinstance(item, sv.TimedStatement):
            guards, clocking = timing(item.timing)
            walk(item.stmt, guards, clocking)
            return sv.VisitAction.Skip
        elif isinstance(item, sv.ForLoopStatement):
            guards = references(item.stopExpr)
            controls.update(guards)
            for expr in (*item.initializers, *item.steps):
                walk(expr)
            walk(item.body, guards)
            return sv.VisitAction.Skip
        elif isinstance(item, sv.ForeachLoopStatement):
            guards = references(item.arrayRef)
            controls.update(guards)
            walk(item.body, guards)
            return sv.VisitAction.Skip
        elif isinstance(item, (sv.WhileLoopStatement, sv.DoWhileLoopStatement, sv.RepeatLoopStatement)):
            guards = references(item.count if isinstance(item, sv.RepeatLoopStatement) else item.cond)
            controls.update(guards)
            walk(item.body, guards)
            return sv.VisitAction.Skip

    walk(node)
    return {"reads": sorted(reads), "writes": sorted(writes), "controls": sorted(controls), "events": sorted(events)}


def build_scopes(root, source):
    scopes = []
    sources = {}

    def add_scope(instance, parent=None):
        path = instance.hierarchicalPath
        index = len(scopes)
        scope = {"index": index, "parent": parent, "path": path, "module": instance.definition.name,
                 "location": location(source, instance.definition.location), "children": [], "ports": [],
                 "processes": [], "nets": {}, "drivers": {}}
        source_key = (scope["module"], scope["location"])
        if source_key not in sources:
            sources[source_key] = definition_source(instance.definition, source)
        scope["source"] = sources[source_key]
        scopes.append(scope)
        for port in instance.body.portList:
            direction = port_direction(port)
            if isinstance(port, sv.InterfacePortSymbol):
                nets = {port.hierarchicalPath}
                type_name = "interface" + ("." + port.modport if port.modport else "")
                shape = {"width": 1, "range": None}
            else:
                type_name = str(port.type)
                shape = signal_shape(port.type)
                nets = set()
                for part in port.ports if isinstance(port, sv.MultiPortSymbol) else [port]:
                    if part.internalSymbol is not None:
                        name = signal_name(part.internalSymbol)
                        if name:
                            nets.add(name)
                    nets.update(references(part.internalExpr))
            scope["ports"].append({"name": port.name, "dir": direction, "type": type_name, "nets": sorted(nets), **shape})

        for item in members(instance.body):
            if isinstance(item, (sv.NetSymbol, sv.VariableSymbol)):
                scope["nets"][item.hierarchicalPath] = signal_shape(item.type)
            if isinstance(item, sv.InstanceSymbol):
                child = add_scope(item, index)
                scope["children"].append({"index": child, "name": item.hierarchicalPath.removeprefix(path + "."),
                                          "module": item.definition.name, "ports": [binding(p, item) for p in item.portConnections]})
                continue
            if isinstance(item, sv.ContinuousAssignSymbol):
                kind, node = "assign", item.assignment
            elif isinstance(item, sv.ProceduralBlockSymbol):
                kind = {"AlwaysFF": "always_ff", "AlwaysComb": "always_comb", "AlwaysLatch": "always_latch"}.get(
                    item.procedureKind.name, item.procedureKind.name.lower())
                node = item.body
            elif isinstance(item, (sv.NetSymbol, sv.VariableSymbol)) and item.initializer is not None:
                kind, node = "net assign" if isinstance(item, sv.NetSymbol) else "initializer", item.initializer
            elif isinstance(item, sv.PrimitiveInstanceSymbol):
                kind, node = item.primitiveType.name, None
            else:
                continue
            data = process_flow(node, drivers=scope["drivers"], source=source)
            if isinstance(item, (sv.NetSymbol, sv.VariableSymbol)):
                name = item.hierarchicalPath
                data["writes"] = [name]
                record = assignment_driver(node, data["reads"], data["controls"], data["events"], node.sourceRange, source)
                if kind == "initializer":
                    record["kind"] = "initialization"
                scope["drivers"].setdefault(name, []).append(record)
            if isinstance(item, sv.PrimitiveInstanceSymbol):
                for port, expr in zip(item.primitiveType.ports, item.portConnections):
                    if port.direction.name == "In":
                        data["reads"].extend(sorted(references(expr)))
                    else:
                        w, r = targets(expr.left if isinstance(expr, sv.AssignmentExpression) else expr)
                        data["writes"].extend(sorted(w))
                        data["reads"].extend(sorted(r))
            if any(data.values()):
                scope["processes"].append({"kind": kind, "location": location(source, item.location), **data})
        return index

    add_scope(root)
    return scopes
