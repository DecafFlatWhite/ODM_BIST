"""Pin mapping for combinational Verilog-2005 benchmarks.

Accept ANSI or separate input/output declarations with simple identifiers and
one optional packed range of nonnegative decimal literals. Use a flattened
interface for macros, inouts, parameterized widths or port expressions.
This reader extracts the interface only. Compile the netlist to check its body.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
_TOKEN = re.compile(
    r'\s+|//[^\r\n]*|/\*.*?\*/|/\*|"(?:[^"\\]|\\.)*"|'
    r'\\\S+|`\w+|[A-Za-z_][A-Za-z0-9_$]*|[0-9][0-9_]*|.', re.S
)
_DIRECTIONS = {"input", "output", "inout"}
_SAFE_DIRECTIVES = {"`timescale", "`default_nettype", "`resetall", "`celldefine", "`endcelldefine"}
_KEYWORDS = set("""
always and assign automatic begin buf bufif0 bufif1 case casex casez cell
cmos config deassign default defparam design disable edge else end endcase
endconfig endfunction endgenerate endmodule endprimitive endspecify endtable
endtask event for force forever fork function generate genvar highz0 highz1
if ifnone incdir include initial inout input instance integer join large
liblist library localparam macromodule medium module nand negedge nmos nor
noshowcancelled not notif0 notif1 or output parameter pmos posedge primitive
pull0 pull1 pulldown pullup pulsestyle_ondetect pulsestyle_onevent rcmos real
realtime reg release repeat rnmos rpmos rtran rtranif0 rtranif1 scalared
showcancelled signed small specify specparam strong0 strong1 supply0 supply1
table task time tran tranif0 tranif1 tri tri0 tri1 triand trior trireg
unsigned use uwire vectored wait wand weak0 weak1 while wire wor xnor xor
""".split())


def _tokens(source):
    for match in _TOKEN.finditer(source):
        token = match[0]
        if token in ('/*', '"'):
            raise ValueError("Unterminated comment or string in CUT")
        if token.isspace() or token.startswith(("//", "/*")) or token in _SAFE_DIRECTIVES:
            continue
        if token.startswith("`"):
            raise ValueError(f"Preprocess the CUT first. Unsupported directive or macro {token}")
        yield token


def _name(token):
    if not _NAME.fullmatch(token) or token in _KEYWORDS:
        raise ValueError(f"Expected a simple Verilog-2005 identifier, got {token!r}")
    return token


def _fields(tokens, separator):
    start = 0
    for i, token in enumerate(tokens):
        if token == separator:
            yield tokens[start:i]
            start = i + 1
    yield tokens[start:]


@dataclass(frozen=True)
class _Port:
    direction: str
    # Indices are ordered from the least significant bit to the most significant.
    indices: range | tuple[None]


def _declarations(tokens, ansi):
    spec = None
    for field in _fields(tokens, ","):
        if not field:
            raise ValueError("Empty pin in port list")
        if field[0] in _DIRECTIONS:
            if spec is not None and not ansi:
                raise ValueError("Missing semicolon between port declarations")
            direction = field.pop(0)
            if direction == "inout":
                raise ValueError("Bidirectional inout ports require a hand-written adapter")
            if field[:1] == ["wire"] or (direction == "output" and field[:1] == ["reg"]):
                field.pop(0)
            if field[:1] == ["signed"]:
                field.pop(0)
            indices = (None,)
            if field[:1] == ["["]:
                if (len(field) < 6 or field[2] != ":" or field[4] != "]" or
                        not all(re.fullmatch(r"[0-9][0-9_]*", field[i]) for i in (1, 3))):
                    raise ValueError("Use a fixed packed range with decimal bounds, e.g. [7:0]")
                left, right = (int(field[i].replace("_", "")) for i in (1, 3))
                step = 1 if left >= right else -1
                indices = range(right, left + step, step)
                del field[:5]
            spec = _Port(direction, indices)
        if len(field) != 1 or spec is None:
            raise ValueError(f"Unsupported port declaration near {' '.join(field)!r}")
        yield _name(field[0]), spec


def _read_ports(source, top):
    _name(top)
    tokens = list(_tokens(source))
    starts = [i for i, t in enumerate(tokens[:-1])
              if t in ("module", "macromodule") and tokens[i + 1] == top]
    if len(starts) != 1:
        raise ValueError(f"Expected one definition of module {top}, found {len(starts)}")
    start = starts[0] + 2
    if tokens[start:start + 1] != ["("]:
        raise ValueError(f"Expected a plain port list for {top}. Flatten module parameters first.")
    try:
        end = tokens.index("endmodule", start)
        stop = tokens.index(")", start, end)
    except ValueError as exc:
        raise ValueError(f"Unterminated module or interface for {top}") from exc
    header, body = tokens[start + 1:stop], tokens[stop + 2:end]
    if not header or tokens[stop + 1] != ";" or "(" in header or "module" in body:
        raise ValueError(f"Malformed or unsupported port list for {top}")

    if header[0] in _DIRECTIONS:
        pins = list(_declarations(header, ansi=True))
        if len(dict(pins)) != len(pins):
            raise ValueError(f"Duplicate pin in the header of {top}")
        return pins

    # Older netlists often declare directions in a different order from the header.
    names = []
    for field in _fields(header, ","):
        if len(field) != 1:
            raise ValueError("Use simple port names in the module header")
        names.append(_name(field[0]))
    if len(set(names)) != len(names):
        raise ValueError(f"Duplicate pin in the header of {top}")
    specs = {}
    redeclared = {}
    header_names = set(names)
    for statement in _fields(body, ";"):
        if not statement:
            continue
        if statement[0] in _DIRECTIONS:
            for name, spec in _declarations(statement, ansi=False):
                if name in specs:
                    raise ValueError(f"Duplicate declaration for {top}.{name}")
                specs[name] = spec
        elif statement[0] in ("wire", "reg") and "=" not in statement:
            # Gate netlists often repeat their I/O declarations as wires. Some
            # frontends infer a vector from that second declaration alone.
            if header_names.intersection(statement):
                for name, spec in _declarations(["output", *statement], ansi=False):
                    if name in header_names:
                        if name in redeclared:
                            raise ValueError(f"Repeated net declaration for {top}.{name}")
                        redeclared[name] = spec.indices
        elif _DIRECTIONS.intersection(statement):
            raise ValueError("Unsupported nested or decorated port declaration")
    mismatch = sorted(set(names) ^ specs.keys())
    if mismatch:
        raise ValueError(f"Header and input/output declarations disagree for {top}: {mismatch}")
    for name, indices in redeclared.items():
        if specs[name].indices != indices:
            raise ValueError(f"Conflicting port and net ranges for {top}.{name}")
    return [(name, specs[name]) for name in names]


def make_wrapper(source: str, top: str) -> tuple[str, str, int, int]:
    """Return wrapper text, bit map CSV, input width N and output width M."""
    if top == "cut_wrapper":
        raise ValueError("Rename the benchmark module. cut_wrapper is the generated wrapper.")
    widths = {"x": 0, "y": 0}
    mapping = io.StringIO()
    writer = csv.writer(mapping, lineterminator="\n")
    writer.writerow(["bus", "bus_bit", "direction", "port", "port_bit"])
    connections = []
    for name, spec in _read_ports(source, top):
        bus = "x" if spec.direction == "input" else "y"
        lo = widths[bus]
        try:
            hi = lo + len(spec.indices) - 1
        except OverflowError as exc:
            raise ValueError(f"Invalid port width for {top}.{name}") from exc
        if hi >= 1_000_000:
            raise ValueError(f"Refusing to expand more than one million bits on bus {bus}")
        part = str(lo) if lo == hi else f"{hi}:{lo}"
        connections.append(f"        .{name}({bus}[{part}])")
        for offset, index in enumerate(spec.indices):
            writer.writerow([bus, lo + offset, spec.direction, name, index])
        widths[bus] = hi + 1
    n, m = widths["x"], widths["y"]
    if not n or not m:
        raise ValueError(f"{top} needs at least one input bit and one output bit")
    wrapper = (
        "// Generated in module header order. See pin_mapping.csv for bit order.\n"
        "module cut_wrapper (\n"
        f"    input  wire [{n - 1}:0] x,\n"
        f"    output wire [{m - 1}:0] y\n"
        ");\n"
        f"    {top} u_cut (\n"
        + ",\n".join(connections)
        + "\n    );\nendmodule\n"
    )
    return wrapper, mapping.getvalue(), n, m
