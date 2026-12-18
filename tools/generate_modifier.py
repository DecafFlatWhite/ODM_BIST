"""Offline ODM cube selection and Verilog-2005 export. Requires Python 3.10+."""
from __future__ import annotations

import argparse
import heapq
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

Cube = tuple[int, int]  # mask, value. Bit 0 is the rightmost address bit.
METHODS = ("thesis", "largest", "greedy", "expanded")


@dataclass(frozen=True)
class Trace:
    bits: str  # leftmost character is cycle 0
    signature: int
    misr_width: int

    @property
    def width(self):
        return max(1, (len(self.bits) - 1).bit_length())


def read_trace(path, misr_width=None, test_len=None):
    """Read exactly one ordered run. Ignore simulator text and optional # prefixes."""
    raw = Path(path).read_bytes()
    # Windows PowerShell 5 commonly writes redirected text as UTF-16.
    encoding = "utf-16" if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else "utf-8-sig"
    records = raw.decode(encoding, errors="replace").splitlines()
    bits, final, meta = [], None, None
    for line_no, raw_line in enumerate(records, 1):
        line = raw_line.lstrip(" \t#")
        if not re.match(r"^(TRACE|FINAL|META)\s*,", line):
            continue
        f = [field.strip() for field in line.split(",")]
        if final is not None:
            raise ValueError(f"line {line_no}: records after FINAL. Export just one run.")
        if f[0] == "META":
            if bits or meta or len(f) != 3 or not all(re.fullmatch("[0-9]+", x) for x in f[1:]):
                raise ValueError(f"line {line_no}: expected one META,L,M before the trace")
            meta = int(f[1]), int(f[2])
            if misr_width is not None and misr_width != meta[1]:
                raise ValueError("MISR width conflicts with META")
            if test_len is not None and test_len != meta[0]:
                raise ValueError("test length conflicts with META")
            test_len, misr_width = meta
        elif f[0] == "TRACE":
            if len(f) != 3 or not re.fullmatch("[0-9]+", f[1]) or f[2] not in ("0", "1"):
                raise ValueError(f"line {line_no}: expected TRACE,decimal_index,0 or 1 (check X/Z)")
            if int(f[1]) != len(bits):
                raise ValueError(f"line {line_no}: expected address {len(bits)}, got {f[1]}")
            bits.append(f[2])
        else:
            if len(f) != 2 or not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]+", f[1]):
                raise ValueError(f"line {line_no}: expected FINAL,hex_signature (check X/Z)")
            final = int(f[1], 16)
    if not bits or final is None:
        raise ValueError("need TRACE rows starting at 0 and one FINAL signature")
    if test_len is not None and len(bits) != test_len:
        raise ValueError(f"expected {test_len} cycles, got {len(bits)}")
    if misr_width is None or misr_width < 1:
        raise ValueError("specify the positive CUT output width with --misr-width M or META,L,M")
    if final.bit_length() > misr_width:
        raise ValueError("FINAL exceeds the MISR width")
    return Trace("".join(bits), final, misr_width)


def flags(bits):
    """Yield set bits as powers of two."""
    while bits:
        low = bits & -bits
        yield low
        bits ^= low


def doubles(cube):
    """Remove each specified literal, one at a time."""
    mask, value = cube
    for flag in flags(mask):
        yield mask ^ flag, value & ~flag


def pattern(cube, width):
    mask, value = cube
    return "".join("x" if not mask & (1 << j) else str((value >> j) & 1)
                   for j in reversed(range(width)))


def addresses(cube, length):
    """Enumerate matching addresses, including overlaps but excluding unused rows."""
    mask, value = cube
    free = ((1 << (length - 1).bit_length()) - 1) & ~mask
    subset = free
    while True:
        if (value | subset) < length:
            yield value | subset
        if not subset:
            break
        subset = (subset - 1) & free


class Table:
    """Bit i of a coverage integer represents test cycle i."""
    def __init__(self, bits):
        if not bits or set(bits) - {"0", "1"}:
            raise ValueError("expected a nonempty binary sequence")
        self.bits = bits
        self.length = len(bits)
        self.width = max(1, (self.length - 1).bit_length())
        self.full = (1 << self.width) - 1
        self.valid = (1 << self.length) - 1
        self.ones = int(bits[::-1], 2)
        self.zeros = self.valid ^ self.ones
        self.domain = (1 << (self.full + 1)) - 1
        # Each column marks all addresses for which a particular bit is 1.
        self.columns = {step: (self.domain // ((1 << step) + 1)) << step
                        for step in flags(self.full)}

    def hits(self, cube):
        mask, value = cube
        hits = self.valid
        for flag in flags(mask):
            col = self.columns[flag]
            hits &= col if value & flag else ~col
        return hits

    def primes(self):
        """Bit-parallel Quine-McCluskey. A wildcard set indexes all its legal bases."""
        # Merge the two halves along each free dimension. Unvisited rows are DC.
        groups = [self.domain ^ self.zeros]
        for free in range(1, self.full + 1):
            flag = free & -free
            rows = groups[free ^ flag]
            groups.append(rows & (rows >> flag) & ~self.columns[flag])
        for free, rows in enumerate(groups):
            mask = self.full ^ free
            # The smallest address in any useful cube must be a visited one.
            prime = rows & self.ones
            for flag in flags(mask):
                if not prime:
                    break
                merged = groups[free | flag]
                prime &= ~(merged | (merged << flag))
            for vertex in flags(prime):
                yield mask, vertex.bit_length() - 1

    def seeded_cover(self):
        """Bound memory for long traces by expanding uncovered seeds in two orders."""
        uncovered = self.ones
        steps = list(flags(self.full))
        while uncovered:
            seed = uncovered & -uncovered
            addr = seed.bit_length() - 1
            best = None
            for order in (steps, reversed(steps)):
                hits, mask = seed, self.full
                for flag in order:
                    other = hits >> flag if addr & flag else hits << flag
                    if not other & self.zeros:
                        hits |= other
                        mask ^= flag
                rank = (-(hits & uncovered).bit_count(), mask.bit_count(), mask)
                if best is None or rank < best[0]:
                    best = rank, (mask, mask & addr), hits
            yield best[1]
            uncovered &= ~best[2]

    def exact_cover(self):
        """Construct an irredundant SOP with zero error on visited addresses."""
        if not self.ones:
            return []
        if not self.zeros:
            return [(0, 0)]
        if self.width <= 13:
            selected = greedy(self, list(self.primes()), self.length)
        else:
            selected = list(self.seeded_cover())
        # Reverse deletion preserves exact coverage while removing redundant terms.
        counts = [0] * self.length
        for cube in selected:
            for a in addresses(cube, self.length):
                counts[a] += 1
        kept = []
        for cube in reversed(selected):
            if any(counts[a] == 1 for a in addresses(cube, self.length)):
                kept.append(cube)
            else:
                for a in addresses(cube, self.length):
                    counts[a] -= 1
        return sorted(kept, key=lambda c: (c[0].bit_count(), -self.hits(c).bit_count(), c))


def greedy(table, candidates, budget):
    """Select maximum marginal net gain, updating only terms touched by each pick."""
    pool = sorted(set(candidates))
    owners = [[] for _ in range(table.length)]
    scores = [0] * len(pool)
    signs = [1 if b == "1" else -1 for b in table.bits]
    for i, cube in enumerate(pool):
        for addr in addresses(cube, table.length):
            owners[addr].append(i)
            scores[i] += signs[addr]

    def entry(i):
        return -scores[i], pool[i][0].bit_count(), i

    heap = [entry(i) for i, gain in enumerate(scores) if gain > 0]
    heapq.heapify(heap)
    result = []
    while heap and len(result) < budget:
        neg_gain, _, i = heapq.heappop(heap)
        if -neg_gain != scores[i]:
            continue
        result.append(pool[i])
        changed = set()
        for addr in addresses(pool[i], table.length):
            # An OR term can only change addresses previously mapped to zero.
            for j in owners[addr]:
                scores[j] -= signs[addr]
                changed.add(j)
            owners[addr].clear()
        for j in changed:
            if scores[j] > 0:
                heapq.heappush(heap, entry(j))
    return result


def threshold_select(table, cover, budget):
    """Algorithm 4 adaptation, Zorian section 6.2.2. Keep SOP order within a size."""
    if not cover or budget == 0:
        return []
    if len(cover) <= budget:
        return list(cover)
    selected, covered = [], 0
    # Deferred terms keep their last measured gain as a label.
    pending = {cube: None for cube in cover}
    size = {cube: table.width - cube[0].bit_count() for cube in cover}
    k = table.width - 1
    limit = (1 << k) - 2
    while k >= 0 and pending and len(selected) < budget:
        base = (1 << k) - 2
        # The worked example evaluates the new size before revisiting deferred terms.
        order = sorted(pending.items(), key=lambda item: size[item[0]] != k)
        for cube, label in order:
            if size[cube] != k and (label is None or label < limit):
                continue
            best, gain, best_hits = cube, 0, 0
            for candidate in (cube, *doubles(cube)):
                hits = table.hits(candidate) & ~covered
                net = (hits & table.ones).bit_count() - (hits & table.zeros).bit_count()
                if net > gain:  # keep the unexpanded cube on a tie
                    best, gain, best_hits = candidate, net, hits
            if gain > 0 and gain >= limit:
                selected.append(best)
                covered |= best_hits
                del pending[cube]
                if len(selected) == budget:
                    break
            else:
                pending[cube] = gain
        if limit == base:
            k -= 1
            if k < 0:
                break
        base = (1 << k) - 2
        potential = sum(size[c] == k or (v is not None and v >= base)
                        for c, v in pending.items())
        limit = base if potential <= budget - len(selected) else (limit + base) // 2
    return selected


def select(table, cover, method, budget):
    if budget == 0:
        return []
    if len(cover) <= budget:
        return list(cover)
    if method == "largest":
        return cover[:budget]
    if method == "greedy":
        return greedy(table, cover, budget)
    if method == "expanded":
        pool = set(cover)
        for cube in cover:
            pool.update(doubles(cube))
        return greedy(table, pool, budget)
    if method == "thesis":
        return threshold_select(table, cover, budget)
    raise ValueError(f"unknown method {method}")


def measure(table, cubes):
    covered = 0
    literals = 0
    for mask, value in cubes:
        if (value & ~mask) or (mask & ~table.full):
            raise ValueError("invalid cube mask/value")
        covered |= table.hits((mask, value))
        literals += mask.bit_count()
    missed = (table.ones & ~covered).bit_count()
    added = (table.zeros & covered).bit_count()
    return dict(cubes=len(cubes), literals=literals, missed_ones=missed,
                added_ones=added, modified_weight=missed + added)


def pack(cubes, width):
    masks = values = 0
    for mask, value in reversed(cubes):
        masks = (masks << width) | mask
        values = (values << width) | value
    return masks, values


def replay(trace, masks, values, p):
    """Decode packed constants with the actual RTL comparison for each address."""
    aw = trace.width
    field = (1 << aw) - 1
    terms = [((masks >> (i * aw)) & field, (values >> (i * aw)) & field)
             for i in range(p)]
    mismatches = 0
    for addr, b in enumerate(trace.bits):
        s = any((addr & mask) == value for mask, value in terms)
        mismatches += (b == "1") != s
    return mismatches


def optimize(trace, budget, method="auto"):
    if budget < 0:
        raise ValueError("budget must be nonnegative")
    t = Table(trace.bits)
    cover = t.exact_cover() if budget else []
    if budget and measure(t, cover)["modified_weight"]:
        raise RuntimeError("internal error in exact SOP generation")
    methods = METHODS if method == "auto" else (method,)
    choices, stats = {}, {}
    for name in methods:
        terms = select(t, cover, name, budget)
        choices[name] = terms
        stats[name] = measure(t, terms)

    def rank(name):
        m = stats[name]
        return m["modified_weight"], m["cubes"], m["literals"], m["added_ones"]

    chosen = min(methods, key=rank)
    cubes = choices[chosen]
    masks, values = pack(cubes, t.width)
    count = replay(trace, masks, values, len(cubes))
    if count != stats[chosen]["modified_weight"] or len(cubes) > budget:
        raise RuntimeError("packed RTL replay failed")
    detail, covered = [], 0
    for i, cube in enumerate(cubes):
        new = t.hits(cube) & ~covered
        corrected = (new & t.ones).bit_count()
        added = (new & t.zeros).bit_count()
        detail.append(dict(index=i, pattern=pattern(cube, t.width),
                           mask=hex(cube[0]), value=hex(cube[1]),
                           corrected=corrected, introduced=added, gain=corrected-added))
        covered |= new
    return dict(test_len=t.length, addr_w=t.width, misr_width=trace.misr_width,
                budget=budget, original_weight=t.ones.bit_count(),
                sop_cubes=len(cover) if budget else None,
                candidate_generation=("disabled" if not budget else
                                      "bit_parallel_qm" if t.width <= 13 else "seed_expansion"),
                requested_method=method, chosen_method=chosen, results=stats,
                MOD_P=len(cubes), MOD_MASKS=hex(masks), MOD_VALUES=hex(values),
                REF_MISR=hex(trace.signature), REF_COUNT=count, selected=detail)


def render_header(result):
    n, aw, m = result["test_len"], result["addr_w"], result["misr_width"]
    p, cw = result["MOD_P"], n.bit_length()
    pw = max(1, p) * aw
    return (
        f"// Generated for TEST_LEN={n}, ADDR_W={aw}, M={m}\n"
        f"localparam integer MOD_P = {p};\n"
        f"localparam [{pw-1}:0] MOD_MASKS = {pw}'h{result['MOD_MASKS'][2:]};\n"
        f"localparam [{pw-1}:0] MOD_VALUES = {pw}'h{result['MOD_VALUES'][2:]};\n"
        f"localparam [{m-1}:0] REF_MISR = {m}'h{result['REF_MISR'][2:]};\n"
        f"localparam [{cw-1}:0] REF_COUNT = {cw}'d{result['REF_COUNT']};\n"
    )


def write_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False, newline="\n") as tmp:
        tmp.write(content)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path, help="one fault-free run (raw or ModelSim transcript)")
    p.add_argument("--budget", required=True, type=int, help="maximum product terms, 0 disables ODM modification")
    p.add_argument("--misr-width", type=int, help="CUT output width M, required without META")
    p.add_argument("--test-len", type=int, help="expected number of TRACE rows")
    p.add_argument("--method", choices=("auto", *METHODS), default="auto",
                   help="auto compares all four methods and uses the lowest residual count")
    p.add_argument("--output", type=Path, default=Path("modifier_config.vh"))
    p.add_argument("--report", type=Path, help="optional JSON with scores and selected cubes")
    a = p.parse_args()
    try:
        paths = [x.resolve() for x in (a.trace, a.output, a.report) if x is not None]
        if len(set(paths)) != len(paths):
            raise ValueError("input trace, header and report must be distinct files")
        trace = read_trace(a.trace, a.misr_width, a.test_len)
        r = optimize(trace, a.budget, a.method)
        header = render_header(r)
        if a.report:
            write_text(a.report, json.dumps(r, indent=2) + "\n")
        write_text(a.output, header)
    except (ValueError, OSError) as error:
        p.error(str(error))
    print(f"Cycles {r['test_len']} | raw weight {r['original_weight']} | budget {a.budget}")
    print("Method      Cubes  Literals  Missed  Added  Weight")
    for name, row in r["results"].items():
        marker = "*" if name == r["chosen_method"] else " "
        print(f"{marker}{name:<10} {row['cubes']:5} {row['literals']:9} {row['missed_ones']:7}"
              f" {row['added_ones']:6} {row['modified_weight']:7}")
    print(f"Verified packed configuration | REF_MISR={r['REF_MISR']} | REF_COUNT={r['REF_COUNT']}")
    print(f"Wrote {a.output}")


if __name__ == "__main__":
    main()
