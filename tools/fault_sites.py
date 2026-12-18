"""Enumerate declared net bits at the CUT module boundary and inside its body.

Only simple identifiers and fixed decimal ranges are eligible. This is a list
of simulation sites. It does not enumerate gate input branches, implicit nets,
variables, child-module nets or fault-equivalent classes.
"""
from __future__ import annotations

import cut_wrapper as cw


_SCOPE_END = {
    "generate": "endgenerate", "function": "endfunction", "task": "endtask",
    "specify": "endspecify", "begin": "end", "fork": "join",
    "case": "endcase", "casez": "endcase", "casex": "endcase",
}


def _statements(tokens):
    """Yield only declarations at module scope, skipping nested declarations."""
    end = []
    statement = []
    for word in tokens:
        if end and word == end[-1]:
            end.pop()
        elif word in _SCOPE_END:
            end.append(_SCOPE_END[word])
            statement = []
        elif end:
            continue
        elif word == ";":
            if statement:
                yield statement
            statement = []
        elif word in _SCOPE_END.values():
            raise ValueError(f"Unexpected {word} in CUT")
        else:
            statement.append(word)
    if end or statement:
        raise ValueError("Unterminated CUT scope or declaration")


def _strip_initializers(tokens):
    """Preserve the declaration list, including commas outside assignments."""
    expected = []
    result = []
    assigned = False
    rhs = False
    pairs = {"(": ")", "{": "}", "[": "]"}
    for word in tokens:
        if not expected and word == ",":
            if assigned and not rhs:
                raise ValueError("Missing value in net declaration")
            assigned = rhs = False
        elif not expected and word == "=" and not assigned:
            assigned = True
            continue
        elif word in pairs:
            expected.append(pairs[word])
        elif word in pairs.values():
            if not expected or expected.pop() != word:
                raise ValueError("Unbalanced expression in net declaration")
        if assigned:
            rhs = True
        else:
            result.append(word)
    if expected:
        raise ValueError("Unbalanced expression in net declaration")
    if assigned and not rhs:
        raise ValueError("Missing value in net declaration")
    return result


def _output_regs(declaration):
    is_reg = False
    for field in cw._fields(declaration, ","):
        if field and field[0] in cw._DIRECTIONS:
            is_reg = field[:2] == ["output", "reg"]
        if field and is_reg:
            yield field[-1]


def discover(source: str, top: str) -> dict[str, str]:
    """Return site -> 'internal' or 'output' in deterministic net and bit order.

    Internal wires follow declaration order. Output nets follow port order.
    A vector's right bound comes first. Inputs and variable outputs are excluded.
    Input may be the CUT alone or the complete configured Verilog handoff.
    """
    cw._name(top)
    tokens = list(cw._tokens(source))
    matches = [i for i, tok in enumerate(tokens[:-1])
               if tok in ("module", "macromodule") and tokens[i + 1] == top]
    if len(matches) != 1:
        raise ValueError(f"Expected one definition of {top}, found {len(matches)}")
    start = matches[0]
    try:
        stop = tokens.index("endmodule", start)
        cut = tokens.index(";", start, stop)
    except ValueError as exc:
        raise ValueError(f"Unterminated module {top}") from exc
    header = tokens[start:cut + 1]
    body = list(_statements(tokens[cut + 1:stop]))
    directions = [s for s in body if s[0] in cw._DIRECTIONS]
    if header[3:4] and header[3] in cw._DIRECTIONS and directions:
        raise ValueError("Conflicting ANSI and separate port declarations")
    # Reuse the wrapper's port validation without function/task input declarations.
    separate = " ".join(" ".join(s) + ";" for s in directions)
    interface = " ".join(header) + " " + separate + " endmodule"
    ports = dict(cw._read_ports(interface, top))
    variables = set(_output_regs(header[3:-2]))
    for statement in directions:
        variables.update(_output_regs(statement))

    nets = {}
    declared = set()
    unsupported = {"tri", "tri0", "tri1", "trireg", "triand", "trior", "wand", "wor",
                   "uwire", "supply0", "supply1", "logic", "tran", "rtran", "tranif0",
                   "tranif1", "rtranif0", "rtranif1"}
    for statement in body:
        if statement[0] in unsupported:
            raise ValueError(f"Unsupported {statement[0]} in {top}. Use a flat wire netlist.")
        if statement[0] in ("integer", "time", "real", "realtime") and set(ports).intersection(statement):
            raise ValueError(f"Ambiguous port variable in {top}")
        if statement[0] not in ("wire", "reg"):
            if "wire" in statement and statement[0] not in cw._DIRECTIONS:
                raise ValueError("Unsupported or decorated wire declaration. Flatten the CUT first.")
            continue
        decl = _strip_initializers(statement)
        for name, spec in cw._declarations(["output", *decl], ansi=False):
            if name in declared or name in variables:
                raise ValueError(f"Repeated declaration for {top}.{name}")
            declared.add(name)
            if name in ports and spec.indices != ports[name].indices:
                raise ValueError(f"Conflicting ranges for {top}.{name}")
            if statement[0] == "reg":
                variables.add(name)
            elif name not in ports:
                nets[name] = spec.indices

    sites = {}

    def add(name, indices, kind):
        if isinstance(indices, range) and abs(indices.stop - indices.start) > 1_000_000:
            raise ValueError(f"Excessive vector width for {top}.{name}")
        for bit in indices:
            sites[name if bit is None else f"{name}[{bit}]"] = kind

    for name, indices in nets.items():
        add(name, indices, "internal")
    for name, port in ports.items():
        if port.direction == "output" and name not in variables:
            add(name, port.indices, "output")
    return sites
