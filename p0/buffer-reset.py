#!/usr/bin/env python3
"""Repair mapped sequential drive and reset distribution with real SCL cells."""
import os
import re
import sys
from collections import Counter
from pathlib import Path

p = Path(sys.argv[1])
scl = os.environ.get("SCL", "gf180mcu_fd_sc_mcu7t5v0")
liberty = os.environ.get("SCL_LIBERTY")
if not re.fullmatch(r"[A-Za-z0-9_]+", scl):
    raise SystemExit(f"Invalid SCL name: {scl!r}")
if not liberty or not Path(liberty).is_file():
    raise SystemExit("SCL_LIBERTY must name the Liberty used for mapping")
liberty_text = Path(liberty).read_text(errors="replace")
cell_re = re.compile(r'\bcell\s*\(\s*"?([^"()\s]+)"?\s*\)')
lib_cells = set(cell_re.findall(liberty_text))

# fd (gf180mcu_fd_sc_mcu7t5v0) spells buffers buf_N with data pins I/Z. Avalon
# (gf180mcu_as_sc_mcu7t3v3) spells them buff_N with data pins A/Y and has no
# drive-1 buffer. Trying both spellings per drive keeps one ordered ladder:
# fd buf_1/4/8 and AV buff_2/4/8, with AV's buff_2 as the minimum drive.
BUFFER_BASES = ("buf", "buff")


def choose_buffer(strengths):
    for strength in strengths:
        for base in BUFFER_BASES:
            candidate = f"{scl}__{base}_{strength}"
            if candidate in lib_cells:
                return candidate, strength
    tried = ", ".join(f"{base}_{strength}" for strength in strengths for base in BUFFER_BASES)
    raise SystemExit(f"SCL {scl} lacks a required buffer drive (tried {tried})")


def buffer_pins(cell):
    """Detect the single data input and output pin of a Liberty buffer."""
    text = liberty_text.replace("\\\n", " ")
    pin_re = re.compile(r'\bpin\s*\(\s*"?([A-Za-z0-9_]+)"?\s*\)\s*\{')
    matches = list(cell_re.finditer(text))
    for index, match in enumerate(matches):
        if match.group(1) != cell:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end]
        pin_matches = list(pin_re.finditer(body))
        pins = []
        for pin_index, pin_match in enumerate(pin_matches):
            pin_end = pin_matches[pin_index + 1].start() if pin_index + 1 < len(pin_matches) else len(body)
            direction = re.search(r'\bdirection\s*:\s*(\w+)', body[pin_match.end():pin_end])
            if direction:
                pins.append((pin_match.group(1), direction.group(1)))
        inputs = [name for name, direction in pins if direction == "input"]
        outputs = [name for name, direction in pins if direction == "output"]
        if len(inputs) != 1 or len(outputs) != 1:
            raise SystemExit(f"Expected one data input and one output on {cell}, found {pins}")
        return inputs[0], outputs[0]
    raise SystemExit(f"Buffer cell {cell} not found in {liberty}")


# The external reset delay is deliberately kept at minimum drive; leaf and root
# keep fd's drive-4/8 semantics (AV's buff_4/buff_8 are the same drive points).
external_cell, _ = choose_buffer((1, 2))
leaf_cell, leaf_strength = choose_buffer((4, 2, 1))
root_cell, root_strength = choose_buffer((8, 4, 2, 1))
inpin, outpin = buffer_pins(leaf_cell)
print(f"Buffer ladder: external {external_cell}, leaf {leaf_cell}, root {root_cell}")
print(f"Buffer pins: .{inpin}/.{outpin}")

# Async pin names come from the Liberty: clear/preset attributes name the
# active-low pin for each function, so fd yields RN/SETN and AV yields RN/SN.
clear_pins = set(re.findall(r'\bclear\s*:\s*"!([A-Za-z0-9_]+)"', liberty_text))
preset_pins = set(re.findall(r'\bpreset\s*:\s*"!([A-Za-z0-9_]+)"', liberty_text))
if not clear_pins or not preset_pins:
    raise SystemExit("Liberty does not declare async clear and preset pins")
if clear_pins & preset_pins:
    raise SystemExit(f"Liberty reuses an async pin for clear and preset: {sorted(clear_pins & preset_pins)}")

s = p.read_text()
# fd has drive-scaled dffrnq/dffsnq families, so upgrade the weakest variant to
# the largest available drive. AV's dfsrtp_2 is single-strength: neither family
# exists in the Liberty, so nothing is upgraded and this is a no-op.
dff_replacements = {}
for base in ("dffrnq", "dffsnq"):
    variants = [(strength, f"{scl}__{base}_{strength}") for strength in (4, 2, 1)
                if f"{scl}__{base}_{strength}" in lib_cells]
    if variants:
        dff_replacements[f"{scl}__{base}_1"] = variants[0][1]
for source, target in dff_replacements.items():
    s = s.replace(source, target)
print(f"Sequential drive repair: {len(dff_replacements)} flop families upgraded where supported")

clear_regex = "|".join(re.escape(pin) for pin in sorted(clear_pins))
s, external = re.subn(rf"\.({clear_regex})\(rst_ni\)", r".\1(reset_external_3)", s)
if external != 2:
    raise SystemExit(f"Expected 2 external reset synchronizer sinks, got {external}")
async_regex = "|".join(re.escape(pin) for pin in sorted(clear_pins | preset_pins))
pattern = rf"\.({async_regex})\(\\dut\.rst_ni \)"
counts = Counter(match.group(1) for match in re.finditer(pattern, s))
n = sum(counts.values())
if n != 244:
    raise SystemExit(f"Expected 244 internal reset sinks, got {n}: {dict(sorted(counts.items()))}")
# The PE mapping has 246 flops: 2 external synchronizer flops plus 244 internal
# sinks, of which 231 are async-reset (clear) and 13 async-set (preset). That
# split is fixed by the RTL; only the pin spellings differ across SCLs.
clear_sinks = sum(counts[pin] for pin in clear_pins)
preset_sinks = sum(counts[pin] for pin in preset_pins)
if clear_sinks != 231 or preset_sinks != 13:
    raise SystemExit(
        f"Expected 231 async-reset and 13 async-set internal sinks, got "
        f"{clear_sinks} and {preset_sinks}: {dict(sorted(counts.items()))}")
i = 0
def sink(m):
    global i
    group = i // 8
    i += 1
    return f".{m.group(1)}(reset_leaf_{group})"
s = re.sub(pattern, sink, s)
count = (n + 7) // 8
cells_out = []
for stage in range(4):
    source = "rst_ni" if stage == 0 else f"reset_external_{stage-1}"
    cells_out += [f"  wire reset_external_{stage};", f"  {external_cell} reset_external_buf_{stage} (.{inpin}({source}), .{outpin}(reset_external_{stage}));"]
for root in range((count + 7) // 8):
    cells_out += [f"  wire reset_root_{root};", f"  {root_cell} reset_root_buf_{root} (.{inpin}(\\dut.rst_ni ), .{outpin}(reset_root_{root}));"]
for leaf in range(count):
    cells_out += [f"  wire reset_leaf_{leaf};", f"  {leaf_cell} reset_leaf_buf_{leaf} (.{inpin}(reset_root_{leaf // 8}), .{outpin}(reset_leaf_{leaf}));"]
s = s.replace("endmodule", "\n".join(cells_out) + "\nendmodule")
p.write_text(s)
print(f"Reset tree: {n} sinks, {count} {leaf_strength}-drive leaves, {(count+7)//8} {root_strength}-drive roots")
