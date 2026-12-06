#!/usr/bin/env python3
"""Resolve or assemble standard-cell Liberty files for a selected GF180 SCL."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import sys

DEFAULT_SCL = "gf180mcu_as_sc_mcu7t3v3"
DEFAULT_PDK_ROOT = Path(__file__).resolve().parents[1] / "gf180mcu"
CELL_RE = re.compile(r'\bcell\s*\(\s*"?([^"()\s]+)"?\s*\)')


def _cell_blocks(text):
    """Extract balanced cell groups, respecting quoted strings and comments."""
    blocks = []
    for match in CELL_RE.finditer(text):
        open_brace = text.find("{", match.end())
        if open_brace < 0:
            continue
        depth = 0
        quote = escaped = line_comment = block_comment = False
        for i in range(open_brace, len(text)):
            ch = text[i]
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if line_comment:
                if ch == "\n":
                    line_comment = False
            elif block_comment:
                if ch == "*" and nxt == "/":
                    block_comment = False
                else:
                    continue
            elif quote:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    quote = False
            elif ch == "/" and nxt == "/":
                line_comment = True
            elif ch == "/" and nxt == "*":
                block_comment = True
            elif ch == '"':
                quote = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    blocks.append(text[match.start():i + 1])
                    break
        else:
            raise ValueError(f"unterminated Liberty cell {match.group(1)}")
    return blocks


def _assemble(header_path, cell_paths, output):
    """Join a library header and per-cell excerpts into one Liberty library."""
    header = Path(header_path).read_text()
    closing = header.rfind("\n}")
    if closing < 0:
        raise ValueError(f"no library closing brace in {header_path}")
    cells = []
    for path in cell_paths:
        cells.extend(_cell_blocks(Path(path).read_text()))
    if not cells:
        raise ValueError("per-cell Liberty inputs contain no cell blocks")
    names = [CELL_RE.search(block).group(1) for block in cells]
    if len(names) != len(set(names)):
        raise ValueError("duplicate cell names in Liberty inputs")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f"{output.name}.{os.getpid()}.tmp")
    temporary.write_text(header[:closing].rstrip() + "\n" + "\n".join(cells) + "\n}\n")
    temporary.replace(output)
    return output.resolve()


def _direct_library(directory, scl, corner):
    if not directory.is_dir():
        return None
    for name in (f"{scl}__{corner}.combined.lib", f"{scl}__{corner}.lib"):
        path = directory / name
        if path.is_file() and path.stat().st_size:
            return path.resolve()
    return None


def _source_assembly(root, scl, corner, cache_dir):
    header = root / "liberty" / f"{scl}__{corner}.lib"
    cells_dir = root / "cells"
    cells = sorted(path for path in cells_dir.rglob(f"{scl}__*__{corner}.lib")
                   if path.is_file() and path.stat().st_size) if cells_dir.is_dir() else []
    if not header.is_file() or not cells:
        return None
    sources = [header, *cells]
    digest = hashlib.sha256()
    for path in sources:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    output = cache_dir / f"{scl}__{corner}.{digest.hexdigest()[:16]}.combined.lib"
    if not output.is_file():
        _assemble(header, cells, output)
    return output.resolve()


def find_liberty(scl, corner, p0_lib_dir=None, pdk_root=None, scl_lib_dir=None):
    """Find the requested library; use only the named SCL and corner."""
    if not scl or not re.fullmatch(r"[A-Za-z0-9_]+", scl):
        raise ValueError(f"invalid SCL name: {scl!r}")
    if not corner or not re.fullmatch(r"[A-Za-z0-9_]+", corner):
        raise ValueError(f"invalid library corner: {corner!r}")

    roots = []
    if scl_lib_dir:
        roots.append(Path(scl_lib_dir))
    if p0_lib_dir:
        roots.append(Path(p0_lib_dir))
    pdk = Path(pdk_root) if pdk_root else None
    if pdk:
        roots.append(pdk / "libs.ref" / scl / "lib")
        pdk_name = os.environ.get("PDK", "gf180mcuD")
        versions = pdk / "ciel" / "gf180mcu" / "versions"
        roots.extend(sorted(versions.glob(f"*/{pdk_name}/libs.ref/{scl}/lib")))
        roots.extend(sorted(versions.glob(f"*/libs.ref/{scl}/lib")))

    attempted = []
    for directory in roots:
        found = _direct_library(directory, scl, corner)
        if found:
            return found
        attempted.append(directory)

    cache_dir = (Path(p0_lib_dir) if p0_lib_dir else Path(__file__).resolve().parent / "lib").parent / ".cache" / "combined-liberty"
    if pdk:
        found = _source_assembly(pdk, scl, corner, cache_dir)
        if found:
            return found

    searched = "\n".join(f"  {directory}" for directory in attempted) or "  (no library directories configured)"
    raise FileNotFoundError(f"no Liberty found for SCL={scl}, corner={corner}; searched:\n{searched}")


def cells_in_liberty(liberty):
    return set(CELL_RE.findall(Path(liberty).read_text()))


def find_driver_cell(liberty, scl):
    available = cells_in_liberty(liberty)
    # fd spells buffers buf_N; Avalon spells them buff_N (with no buff_1).
    for strength in (4, 2, 1):
        for base in ("buf", "buff"):
            candidate = f"{scl}__{base}_{strength}"
            if candidate in available:
                return candidate
    raise ValueError(
        f"no buffer driver cell found in selected Liberty for {scl} "
        f"(tried buf_4/buff_4, buf_2/buff_2, buf_1/buff_1)")


def write_abc_constraints(template, output, driver_cell):
    """Write selected-library constraints with a matched input driver cell."""
    text = Path(template).read_text()
    text, count = re.subn(r"(?m)^set_driving_cell\s+\S+\s*$", f"set_driving_cell {driver_cell}", text)
    if count != 1:
        raise ValueError(f"expected one set_driving_cell line in {template}, found {count}")
    Path(output).write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scl", default=os.environ.get("SCL", DEFAULT_SCL))
    parser.add_argument("--corner", required=True)
    parser.add_argument("--p0-lib-dir", type=Path, default=Path(__file__).resolve().parent / "lib")
    parser.add_argument("--pdk-root", type=Path, default=Path(os.environ.get("PDK_ROOT", DEFAULT_PDK_ROOT)))
    parser.add_argument("--scl-lib-dir", type=Path, default=os.environ.get("SCL_LIB_DIR"))
    parser.add_argument("--abc-constr-template", type=Path)
    parser.add_argument("--abc-constr-output", type=Path)
    args = parser.parse_args()
    try:
        liberty = find_liberty(args.scl, args.corner, args.p0_lib_dir, args.pdk_root, args.scl_lib_dir)
        if bool(args.abc_constr_template) != bool(args.abc_constr_output):
            raise ValueError("--abc-constr-template and --abc-constr-output must be used together")
        if args.abc_constr_template:
            driver = find_driver_cell(liberty, args.scl)
            write_abc_constraints(args.abc_constr_template, args.abc_constr_output, driver)
            print(f"ABC driving cell: {driver}", file=sys.stderr)
        print(liberty)
    except (FileNotFoundError, ValueError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
