"""Build the clean design and run the fault site selected in tb/tb_demo.v."""
from __future__ import annotations

import argparse
import csv
import io
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from cut_wrapper import make_wrapper
import generate_modifier as gm

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "generated"
CORE = ("bist_controller", "lfsr_ipg", "misr", "modifier",
        "odm_compressor", "signature_compare", "odm_bist")
METHODS = ("auto", *gm.METHODS)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(obj):
    return json.dumps(obj, indent=2, ensure_ascii=True) + "\n"


def json_file(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return data


def integer(value, name, low, high=None):
    if type(value) is str:
        try:
            value = int(value, 0)
        except ValueError:
            raise ValueError(f"{name} must be an integer or a string like 0x1d") from None
    if type(value) is not int or value < low or (high is not None and value > high):
        bound = f"{low} through {high}" if high is not None else f"{low} or larger"
        raise ValueError(f"{name} must be an integer from {bound}")
    return value


def read_config(path, budget, method):
    cfg = json_file(path)
    required = {"benchmark", "test_length", "ipg_polynomial", "misr_polynomial"}
    optional = {"source", "top", "ipg_seed", "cube_budget", "selection_method"}
    if required - cfg.keys():
        raise ValueError(f"Missing settings: {sorted(required - cfg.keys())}")
    if cfg.keys() - (required | optional):
        raise ValueError(f"Unknown settings: {sorted(cfg.keys() - required - optional)}")
    name = cfg["benchmark"]
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
        raise ValueError("Use a simple file stem for benchmark, e.g. c1908")
    top = cfg.get("top", name)
    if not isinstance(top, str) or top in (*CORE, "bist_top", "cut_wrapper", "tb_demo"):
        raise ValueError("Use a CUT module name that does not conflict with the BIST or bench")
    source_name = cfg.get("source", f"benchmarks/{name}.v")
    if not isinstance(source_name, str):
        raise ValueError("source must name a Verilog file")
    src = (ROOT / source_name).resolve()
    if src.is_relative_to(OUT.resolve()) or src.is_relative_to((ROOT/"handoff").resolve()):
        raise ValueError("Keep benchmark inputs outside generated/ and handoff/")
    if not src.is_file():
        raise ValueError(f"Missing CUT {src}. Copy your netlist there or set source in {path.name}.")
    source_bytes = src.read_bytes()
    source = source_bytes.decode("utf-8-sig")
    wrapper, pins, n, m = make_wrapper(source, top)
    # Keep all HDL widths positive, including a one-cycle test.
    length = integer(cfg["test_length"], "test_length", 1, 2**31 - 2)
    ipg = integer(cfg["ipg_polynomial"], "ipg_polynomial", 1, (1 << n) - 1)
    misr = integer(cfg["misr_polynomial"], "misr_polynomial", 1, (1 << m) - 1)
    seed = integer(cfg.get("ipg_seed", 1), "ipg_seed", 1, (1 << n) - 1)
    if not ipg & 1 or not misr & 1:
        print("Warning: an even feedback mask has zero constant term. Check the polynomial.")
    b = integer(cfg.get("cube_budget", 50) if budget is None else budget, "cube_budget", 0)
    method = cfg.get("selection_method", "auto") if method is None else method
    if method not in METHODS:
        raise ValueError(f"selection_method must be one of {', '.join(METHODS)}")
    settings = dict(benchmark=name, top=top, n=n, m=m, test_length=length,
                    addr_w=max(1, (length - 1).bit_length()), count_w=length.bit_length(),
                    ipg_polynomial=hex(ipg), misr_polynomial=hex(misr), ipg_seed=hex(seed),
                    cube_budget=b, selection_method=method, source_sha256=sha(source_bytes))
    return settings, source, wrapper, pins, src


def render_config(c):
    return f"""// Generated from the selected CUT and the user's settings.
localparam integer N = {c['n']};
localparam integer M = {c['m']};
localparam integer L = {c['test_length']};
localparam integer ADDR_W = {c['addr_w']};
localparam integer COUNT_W = {c['count_w']};
localparam [N-1:0] IPG_POLY = {c['n']}'h{c['ipg_polynomial'][2:]};
localparam [M-1:0] MISR_POLY = {c['m']}'h{c['misr_polynomial'][2:]};
localparam [N-1:0] IPG_SEED = {c['n']}'h{c['ipg_seed'][2:]};
"""


def build_design(source, wrapper, config, modifier):
    # Compile this exact source in the simulator. No include path or defines
    # are needed by the colleague who receives the configured version.
    rtl = ROOT / "rtl"
    top = (rtl / "bist_top.v").read_text(encoding="utf-8")
    for key, body in (("bist_config", config), ("modifier_config", modifier)):
        marker = '    `include "' + key + '.vh"'
        if top.count(marker) != 1:
            raise ValueError(f"Expected one {marker.strip()} in the top")
        top = top.replace(marker, "\n".join("    " + line for line in body.splitlines()))
    parts = ["// Verilog-2005. Top module: bist_top. Compile this file once.",
             "`timescale 1ns/1ps", "// Benchmark source", source.rstrip(),
             "`resetall\n`timescale 1ns/1ps", wrapper.rstrip()]
    for name in CORE:
        parts.append((rtl / (name + ".v")).read_text(encoding="utf-8").rstrip())
    return "\n\n".join(parts + [top])


def save(name, data):
    gm.write_text(OUT / name, data)


def file_hash(path):
    return sha(path.read_bytes())


def checked_state(wanted, allow_bench_edit=False):
    if wanted == "verified" and not (OUT / "build.json").is_file():
        raise ValueError("No verified design. First run do run_demo.do 50 auto adder "
                         "or a full build for your CUT.")
    state = json_file(OUT / "build.json")
    if state["stage"] != wanted:
        raise ValueError(f"Expected stage {wanted}, found {state['stage']}. Start with prepare.")
    for key, expected in state["hashes"].items():
        if allow_bench_edit and key == "tb/tb_demo.v":
            continue
        if file_hash(ROOT / key) != expected:
            raise ValueError(f"{key} changed during the build. Start again with prepare.")
    for key in ("config", "source"):
        if file_hash(Path(state[key])) != state[key + "_hash"]:
            raise ValueError(f"The {key} file changed. Start again with prepare.")
    return state


def checkpoint(state, stage, paths):
    state["stage"] = stage
    state["hashes"].update({name: file_hash(ROOT / name) for name in paths})
    save("build.json", dump(state))


def prepare(path, budget=None, method=None):
    path = path.resolve()
    c, source, wrapper, pins, src = read_config(path, budget, method)
    config = render_config(c)
    empty = gm.render_header(dict(test_len=c["test_length"], addr_w=c["addr_w"],
                                 misr_width=c["m"], MOD_P=0, MOD_MASKS="0x0",
                                 MOD_VALUES="0x0", REF_MISR="0x0", REF_COUNT=0))
    design = build_design(source, wrapper, config, empty)
    OUT.mkdir(exist_ok=True)
    # Only the scratch outputs of this flow are refreshed. Exports are separate.
    for filename in ("raw.ok","verified.ok","fault.tmp","golden.log","build.json","configured.v",
                     "modifier_config.vh","selection.json"):
        (OUT / filename).unlink(missing_ok=True)
    save("cut_wrapper.v", wrapper)
    save("pin_mapping.csv", pins)
    save("bist_config.vh", config)
    save("calibration.v", design)
    state = dict(settings=c, config=str(path), config_hash=file_hash(path), source=str(src),
                 source_hash=c["source_sha256"], hashes={})
    inputs = [f"rtl/{m}.v" for m in (*CORE, "bist_top")]
    inputs += ["tb/tb_demo.v", "tools/configure_bist.py", "tools/cut_wrapper.py",
               "tools/generate_modifier.py", "generated/cut_wrapper.v",
               "generated/pin_mapping.csv", "generated/bist_config.vh",
               "generated/calibration.v"]
    checkpoint(state, "prepared", inputs)
    print(f"{c['top']}  N={c['n']} M={c['m']} L={c['test_length']} "
          f"IPG={c['ipg_polynomial']} seed={c['ipg_seed']} MISR={c['misr_polynomial']}")
    print("Check generated/pin_mapping.csv. The first pin of each direction starts at bit 0.")


def check_marker(name, length, signature, count, p):
    marker = OUT / name
    if not marker.is_file():
        raise ValueError(f"Testbench did not produce {name}. Check the simulator transcript.")
    row = marker.read_text(encoding="ascii").strip().split(",")
    if (len(row) != 5 or row[0] != "PASS" or
        (int(row[1]), int(row[2], 16), int(row[3]), int(row[4])) != (length, signature, count, p)):
        raise ValueError(f"{name} disagrees with the expected signature, count, length or cube count")


def select():
    state = checked_state("prepared")
    c = state["settings"]
    trace = gm.read_trace(OUT / "golden.log", c["m"], c["test_length"])
    check_marker("raw.ok", len(trace.bits), trace.signature, trace.bits.count("1"), 0)
    (OUT / "verified.ok").unlink(missing_ok=True)
    result = gm.optimize(trace, c["cube_budget"], c["selection_method"])
    header = gm.render_header(result)
    design = build_design(Path(state["source"]).read_bytes().decode("utf-8-sig"),
                          (OUT/"cut_wrapper.v").read_text(encoding="utf-8"),
                          (OUT/"bist_config.vh").read_text(encoding="utf-8"), header)
    save("modifier_config.vh", header)
    save("selection.json", dump(result))
    save("configured.v", design)
    checkpoint(state, "selected", ["generated/" + n for n in
               ("raw.ok","golden.log","selection.json","modifier_config.vh","configured.v")])
    print(f"Raw weight {result['original_weight']}  budget {c['cube_budget']}")
    print("Method      Cubes  Literals  Missed  Added  Weight")
    for name, row in result["results"].items():
        star = "*" if name == result["chosen_method"] else " "
        print(f"{star}{name:<10} {row['cubes']:5} {row['literals']:9} {row['missed_ones']:7}"
              f" {row['added_ones']:6} {row['modified_weight']:7}")
    print(f"REF_MISR={result['REF_MISR']}  REF_COUNT={result['REF_COUNT']}")


def export():
    state = checked_state("selected")
    c = state["settings"]
    r = json_file(OUT / "selection.json")

    check_marker(
        "verified.ok",
        c["test_length"],
        int(r["REF_MISR"], 16),
        r["REF_COUNT"],
        r["MOD_P"]
    )

    checkpoint(state, "verified", ["generated/verified.ok"])

    print("PASS: Clean design verified.")

def begin_fault():
    # Only the bench may change between the clean build and another injection.
    state = checked_state("verified", allow_bench_edit=True)
    bench = ROOT / "tb/tb_demo.v"
    markers = re.findall(r"(?m)^[ \t]*`define[ \t]+ODM_FAULT_NET[ \t]+(\S+)[ \t]*(?://.*)?$",
                         bench.read_text(encoding="utf-8-sig"))
    if len(markers) != 1:
        raise ValueError("Define exactly one ODM_FAULT_NET in tb/tb_demo.v.")
    site = markers[0]
    port = re.fullmatch(r"dut\.cut_out\[([0-9]+)\]", site)
    inside = re.fullmatch(r"dut\.u_wrapper\.u_cut(?:\.[A-Za-z_][A-Za-z0-9_$]*(?:\[[0-9]+\])?)+",site)
    if port:
        if int(port[1]) >= state["settings"]["m"]:
            raise ValueError(f"{site} is outside the CUT output bus.")
    elif not inside:
        raise ValueError("Use dut.cut_out[bit] or a single net below dut.u_wrapper.u_cut.")
    (OUT/"fault.tmp").unlink(missing_ok=True)
    state["trial"] = dict(site=site, bench=file_hash(bench))
    save("build.json", dump(state))
    print(f"Testing {state['settings']['benchmark']} at {site} with the verified configuration.")


def end_fault():
    state = checked_state("verified", allow_bench_edit=True)
    trial = state.pop("trial", None)
    if trial is None or trial["bench"] != file_hash(ROOT/"tb/tb_demo.v"):
        raise ValueError("Run the fault stage again with the same bench throughout.")
    raw = OUT/"fault.tmp"
    lines = raw.read_text(encoding="ascii").splitlines() if raw.exists() else []
    if len(lines) != 3 or lines[-1] != "COMPLETE":
        raise ValueError("Incomplete fault test. See the first simulator error. No new results saved.")
    c, r = state["settings"], json_file(OUT/"selection.json")
    ref, gold = int(r["REF_MISR"], 16), r["REF_COUNT"]
    design = state["hashes"]["generated/configured.v"]
    columns = ["benchmark","site","stuck_at","patterns","first_error_index","changed_patterns",
               "gold_misr","gold_count","misr_signature","odm_count","misr_pass","odm_pass",
               "outcome","design_sha256"]
    rows = []
    for bit, line in enumerate(lines[:2]):
        sa, first, changes, signature, count, mp, op = line.split(",")
        addr, n, sig, value = int(first), int(changes), int(signature,16), int(count)
        length = c["test_length"]
        if (int(sa) != bit or not 0 <= sig < (1 << c["m"]) or not 0 <= value <= length
                or (mp,op) != (str(int(sig == ref)),str(int(value == gold)))
                or not ((n == 0 and addr == -1 and mp == op == "1") or
                        (0 <= addr < length and 1 <= n <= length-addr))):
            raise ValueError(f"Invalid SA{bit} result. No new results saved.")
        outcome = {"00":"both", "01":"misr_only", "10":"odm_only",
                   "11":"both_alias" if n else "unexposed"}[mp+op]
        rows.append([c["benchmark"],trial["site"],sa,length,addr if n else "",n,hex(ref),gold,
                     hex(sig),value,mp,op,outcome,design])
    # Commit a pair only after both injections and clean recovery have completed.
    # A repeat updates the selected site for this design and keeps the other rows.
    dest = OUT/"faults.csv"
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(columns)
    if dest.exists():
        with dest.open(encoding="utf-8",newline="") as f:
            reader = csv.reader(f)
            if next(reader, None) != columns:
                raise ValueError("Unexpected faults.csv header. Save or move the existing file.")
            for row in reader:
                if len(row) != len(columns):
                    raise ValueError("Incomplete row in existing faults.csv.")
                if (row[0],row[1],row[-1]) != (c["benchmark"],trial["site"],design):
                    writer.writerow(row)
    writer.writerows(rows)
    save("faults.csv",output.getvalue())
    save("build.json",dump(state))
    raw.unlink()
    for row in rows:
        print(f"{row[1]} SA{row[2]}  MISR_PASS={row[10]} ODM_PASS={row[11]}  {row[12]}")
    print("Completed. See generated/faults.csv. A pass flag of 0 means detection.")


def simulate(phase):
    # Same bench and compile-time flags as run_demo.do. No SystemVerilog extensions.
    source, flags = {
        "raw": ("calibration", ["-DODM_CALIBRATE"]),
        "clean": ("configured", []),
        "fault": ("configured", ["-DODM_FAULT"]),
    }[phase]
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        exe = str(Path(temp)/"bist.vvp")
        subprocess.run(["iverilog", "-g2005", "-Igenerated", "-s", "tb_demo", *flags,
                        "-o", exe, f"generated/{source}.v", "tb/tb_demo.v"], cwd=ROOT, check=True)
        subprocess.run(["vvp", exe, "+ODM_AUTO"], cwd=ROOT, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=("run", "fault", "prepare", "select", "export",
                                       "begin-fault", "end-fault"), nargs="?", default="prepare")
    ap.add_argument("--config", type=Path, help="JSON path relative to the project root")
    ap.add_argument("--budget", type=int)
    ap.add_argument("--method", choices=METHODS)
    ap.add_argument("--clean-only",action="store_true",help="stop run after clean verification")
    args = ap.parse_args()
    if args.stage not in ("run","prepare") and any(x is not None for x in (args.config,args.budget,args.method)):
        ap.error("Configuration options belong to prepare or run.")
    if args.clean_only and args.stage != "run":
        ap.error("--clean-only applies to run only.")
    try:
        if args.stage in ("run","fault") and not all(shutil.which(t) for t in ("iverilog","vvp")):
            raise ValueError("Install Icarus Verilog on PATH or use run_demo.do in ModelSim.")
        if args.stage in ("prepare","run"):
            prepare(ROOT/(args.config or "config.json"), args.budget, args.method)
        if args.stage == "run":
            sys.stdout.flush()
            simulate("raw")
            select()
            sys.stdout.flush()
            simulate("clean")
            export()
        if args.stage == "fault" or (args.stage == "run" and not args.clean_only):
            begin_fault()
            sys.stdout.flush()
            simulate("fault")
            end_fault()
        elif args.stage in ("select","export","begin-fault","end-fault"):
            {"select":select,"export":export,"begin-fault":begin_fault,"end-fault":end_fault}[args.stage]()
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, csv.Error, subprocess.CalledProcessError) as e:
        ap.error(str(e))


if __name__ == "__main__":
    main()
