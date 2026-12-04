#!/usr/bin/env bash
# Zero-delay Liberty functional models, actual mapped cells; no timing simulation claim.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCL=${SCL:-gf180mcu_fd_sc_mcu7t5v0}
PDK_ROOT=${PDK_ROOT:-$ROOT/gf180mcu}
LIB_SELECTOR="$ROOT/p0/select_liberty.py"
LIB_TAG=$(printf '%s' "$SCL" | tr '[:upper:]' '[:lower:]')
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
exec > >(tee "$ROOT/p0/reports/usb-gate-sim-$SCL-$STAMP.txt") 2>&1
for corner in tt_025C_3v30 ss_125C_3v00; do
  net="$ROOT/p0/reports/usb_fs_nb_pe_${LIB_TAG}__${corner}_mapped.v"
  lib_args=(--scl "$SCL" --corner "$corner" --p0-lib-dir "$ROOT/p0/lib" --pdk-root "$PDK_ROOT")
  [[ -n "${SCL_LIB_DIR:-}" ]] && lib_args+=(--scl-lib-dir "$SCL_LIB_DIR")
  lib=$(python3 "$LIB_SELECTOR" "${lib_args[@]}")
  build="$ROOT/p0/logs/gate-sim/$SCL/$corner"
  mkdir -p "$build"
  shasum -a 256 -c "${net}.inputs.sha256"
  shasum -a 256 "$ROOT/p0/dv/usb_pe_test.cpp" "$0"
  yosys -Q -p "read_liberty -ignore_miss_func $lib; write_verilog -noattr $build/cells.v" > "$build/models.log" 2>&1
  verilator --cc --exe --build -j 4 -Wall -Wno-fatal --assert --top-module usb_fs_nb_pe_top --Mdir "$build" "$build/cells.v" "$net" "$ROOT/p0/dv/usb_pe_test.cpp" > "$build/build.log" 2>&1
  for diff in 0 1; do
    for flip in 0 1; do
      for phase in 0 1 2 3; do
        "$build/Vusb_fs_nb_pe_top" "$diff" "$flip" "$phase"
      done
    done
  done
  echo "PASS: $SCL $corner 368 directed protocol checks on actual mapped netlist"
done
