# GF180 measurement boundary

`soc_boundary_top` places Ibex and the P0 two-endpoint protocol engine side by side.
It exposes CPU memory transactions, USB endpoint controls and debug request externally.
It does **not** implement an executable SoC, mailbox bridge, USB enumeration, memory
macro wrapper, RNG, timer, storage controller or debug interconnect.

## Reproduce

Use the repository Nix environment (`nix develop --no-write-lock-file`) for Yosys,
OpenROAD and Verilator. Current Yosys is 0.69; slang must be installed/enabled.

```sh
python3 -m pip install --target soc/.tools -r soc/requirements.txt
export OPENTITAN=/path/to/locked/opentitan # defaults to sibling ../opentitan
# Must be commit 2e20836f9c9787bad82c84b5ba704223f06c8890.
# FuseSoC 2.4.6 upstream empty waiver workaround described below.
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py ibex --export
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py usbdev --export
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py debug
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py dtm
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py rom
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py boundary
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py firmware_top
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/measure.py usb_top
PYTHONPATH=soc/.tools python3 soc/report.py
python3 soc/sta_ibex.py --corner ss_125C_3v00
python3 soc/power.py --block boundary --period-ns 41.666667
```

`rom`, `firmware_top` and `usb_top` read `firmware/build/u2f.elf`; build the
firmware first. `usb_top` reuses the `usbdev --export` PE file list, so run that
export before it.

Runners honor a `--scl` option and/or the `SCL` environment variable
(default `gf180mcu_fd_sc_mcu7t5v0`); a non-default SCL isolates builds under
`soc/build/<scl>/` and evidence under `soc/evidence/<scl>/`.

Set `YOSYS` / `SLANG_PLUGIN` for nondefault executables/plugin paths. On this machine
SLANG_PLUGIN was `/nix/store/*-yosys-slang/share/yosys/plugins/slang.so` expanded to
the single installed plugin. The `.core` backend arch field is only a FuseSoC export
requirement; `measure.py` performs GF180 mapping itself, not Xilinx synthesis.

The installed FuseSoC schema rejects empty upstream waiver filesets. For this locked
version, change `"minItems": 1` to `"minItems": 0` in
`soc/.tools/fusesoc/capi2/json_schema.py` before exporting. This only relaxes list
validation; no upstream RTL or protected repository source must be patched.
`--ignore-initial` bypasses unsupported initialization constructs; assertions are
excluded for synthesis. This is a measurement concession, not functional proof.

Source manifests hash every elaboration file and the reused P0 TT 3.3V Liberty.
OpenTitan/lowRISC are Apache-2.0 (retain file-specific notices); the debug module
retains PULP Solderpad 0.51 notices. SRAM LEF source (re-pinned 2026-12-05 from
d41c7447 for the SS corner Liberty; all previously pinned views verified
byte-identical at the new rev):
https://github.com/RTimothyEdwards/gf180mcu_ocd_ip_sram/tree/efdbf734d806c2ac3b858d281a5b832625a8e928
Only geometric evidence is included; no macro timing/GDS integration or fabrication
license qualification is implied. Per-file notices remain in the retrieved LEF.

No full PDK technology LEF / compatible macro Liberty+GDS installation was found.
OpenROAD is installed, but a routed SoC floorplan cannot be truthfully produced from
Liberty and SRAM dimensions alone. `capacity.json` is an arithmetic capacity screen.

## Executable development integrations

`soc_firmware_top` now connects actual Ibex to generated ROM, inferred 16 KiB
RAM and MMIO mailbox/timer/button. `soc_boundary_top` above remains the older
measurement boundary and is not this executable integration.
`soc_usb_top` additionally connects the existing two-endpoint PE through
`usb_u2f_bridge` for hardware EP0 plus 64-byte HID mailbox traffic.

```sh
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/test_firmware.py
PYTHONPATH=soc/.tools:firmware/.tools python3 soc/test_usb.py
```
The USB regression drives digital D+/D- and decodes independent CRC/NRZI,
checks descriptors/address/configuration, actual firmware INIT/VERSION, retries,
CRC rejection, duplicate suppression, stall recovery and explicit link reset.
This is not physical-host USB qualification. The top has a **nonpersistent NVM
stub** (erased reads, writes acknowledged/discarded), external test entropy,
inactive button, disabled debug, no attach/VBUS/reset detector and unassigned
VID/PID. No registration/authentication/persistence is claimed. The
`usb_u2f_bridge` EP0/HID controller and `soc_memory_mailbox` bus/MMIO/timer/
button/NVM/RNG glue are now mapped to GF180 (`soc/measure_glue.py`, no OpenTitan
needed) and included in `capacity.json`; the mailbox 16 KiB RAM is screened as an
SRAM macro and `firmware_rom` is counted separately. Full `soc_usb_top`
(Ibex + two-endpoint PE + bridge + mailbox) is now elaborated and mapped to GF180
(`soc/measure.py usb_top`): logic = 668278 µm², plus Harvard `firmware_rom` ×2
blackboxed and counted separately (288260 µm² each). The 16 KiB mailbox RAM is
preserved as `$mem` (SRAM macro), not mapped to flops. With 8 KiB RAM the
light-SoC planning core is 3.857 mm² = 86.5% of the 0.5×1 slot core. On
gf180mcu_fd_sc_mcu9t5v0 the same screen is 4.510 mm²: 89.8% of the 1×0.5
slot core but 101.2% of the 0.5×1 slot - 9t exits the 0.5×1 slot
(`report.py --scl` recompute; per-SCL evidence under `soc/evidence/<scl>/`).

The integrated flow uses `read_slang --blackboxed-module firmware_rom` (flat
elaboration) then `synth -run begin:coarse` (skips `memory_map`, keeps RAM as
`$mem`) and **delay-constrained `abc -liberty <lib> -D 12000`**. Area-oriented
`abc -liberty` does not terminate in practical time on the flat 32×32 Ibex
`multdiv_fast` multiplier and ROM mux trees; the `-D` delay target (as in the P0
PE flow) maps quickly. This is a measurement concession, not timing signoff.

OpenTitan OTBN P-256 + OT HMAC is the preferred crypto route; Mbed TLS is only
a qualified temporary reference/development backend. Integration awaits the
independent `crypto-hw/` interface/dependency assessment, with no speculative OT
driver stub. Do not reject OpenTitan from unmapped generic SRAM flop area or
force capabilities to fit quarter slot. Final combined measurements are pending.

## Ibex pre-layout placement STA (24 MHz contract)

`soc/sta_ibex.py` maps Ibex at the requested corner (delay-constrained
`map -D 20`), structuralizes the clock-gating latch and runs OpenROAD
`repair_design`/`repair_timing` on a trial 1200x1200 um floorplan with global
placement and placement-estimated wire parasitics under the functional-mode
`soc/sta/ibex.sdc` contract. Unbuilt (ideal) clock tree, no CTS/routing or
extraction: a pre-layout feasibility screen, not placement or signoff timing.
`soc/sta/check-results.py` gates on finite slack/TNS and a clean log; TIMING
FAIL is a valid measured outcome. On completion the runner refreshes
`soc/evidence/ibex-sta-slack.rpt` and `ibex-sta-summary.txt`; full stamped run
sets stay under the ignored `soc/reports/`.

SS 125C 3.00V (2026-12-04): setup WNS **-51.6913 ns**, TNS **-71165.96 ns**,
hold **+0.4379 ns** met - effective ~10.7 MHz against the 24 MHz contract.
The same repaired netlist without placement parasitics (gate delays only)
reached WNS -17.55 ns (~17 MHz), so placement wires roughly triple the gap.
24 MHz does not close on gf180mcu_fd_sc_mcu7t5v0 SS pre-layout.

gf180mcu_fd_sc_mcu9t5v0, same flow and same 1200 um trial die: setup WNS
**-67.7483 ns** (TNS -114,041 ns, hold +0.5695 ns met). The same-die number
is utilization-confounded - 9t fills 40.9% of the trial die vs 7t 32.6%, so
its placement parasitics are worse. A utilization-matched companion (die
1350 um: IFP utilization 31.7% vs 7t 32.5%) reaches WNS **-37.8587 ns**
(~12.6 MHz, hold +0.5631 ns) - better than 7t's ~10.7 MHz, still far from
the 24 MHz contract. Stage decomposition on the same netlists (SS):
unrepaired gate-only -188.04 ns vs 7t -221.76; repaired without placement
parasitics -9.68 ns vs 7t -17.55. 9t cells are faster at every
pre-placement stage; switching SCL does not close SS 24 MHz. Evidence:
`gf180mcu_fd_sc_mcu9t5v0/ibex-sta-{summary,slack,nowire-*,die1350-*}` and
`ibex-sta-decomposition.txt`; decision record in `docs/plan.md` §16.

gf180mcu_as_sc_mcu7t3v3 (3.3V-native third-party 7T, audited/repaired
2026-10-28 under /grid/gf180mcu): the same structuralized stage-A netlists
and the shared unmodified `soc/sta/ibex_openroad.tcl` on the same 1200 um
trial die close the SS contract: setup WNS **+16.2377 ns** (TNS 0, hold
+0.4650, check_timing clean, checker exit 0 - effective ~39.3 MHz) vs 7t
-51.6913 and util-matched 9t -37.8587 ns. Gate-level stage-A SS:
**-0.0061 ns** vs 7t -221.76 / 9t -188.04 - both fd SCLs use 5V devices
starved at the 3.00V SS corner (-40% of their native supply; the 3.3V-native
devices sit at -9%), and async-FF CLK->Q drops to 0.06-0.21x fd
(`cell-delays-ss-vs-7t5v0.txt`). Area ladder on the same structuralized
`-sta.v` basis: 7t 393,188.86 / 9t 494,509.88 / as_sc **476,029.12 um2**
(+21.1% vs 7t, -3.7% vs 9t). Latch: `$_DLATCH_N_` maps directly to
`dlxtn_2` (`latch-map-avalon.v`), no clkinv+latq structuralization needed.
Adoption gaps before any SCL switch (decision record `docs/plan.md` §17):
dfsrtp_2 lacks recovery/removal/min_pulse_width arcs (1678 async resets),
liberty power is unusable (leakage 0, internal power on 85/106 cells),
extraction-only LVS, no merged GDS or tap insertion flow. Evidence:
`gf180mcu_as_sc_mcu7t3v3/` (`ibex-sta-summary.txt`, area ladder, census,
cell delays, stage-A/B logs); full stamped runs under the ignored
`soc/reports/avalon-campaign-20261205/`.

## First power screen (default activity, pre-layout)

`soc/power.py` reports OpenSTA activity-propagated power on the already-mapped
GF180 netlists with a global default activity (toggle 0.1, duty 0.5) at TT
3.3V. Order-of-magnitude screen only: default activity (not VCD-driven),
ideal clock, no parasitics/CTS, pre-layout, not signoff; excludes pads/PHY,
SRAM macros and blocks absent from the requested netlist. The mailbox screen
drops the behavioral 16 KiB RAM (`--drop-mem`, screened as an SRAM macro) and
links the two Harvard `firmware_rom` copies with `--extra-netlist`.

| block (TT 3.3V, toggle 0.1) | 24 MHz | 48 MHz |
|---|---|---|
| boundary (Ibex + two-endpoint PE) | 21.68 mW | 43.35 mW |
| usb_u2f_bridge | 14.41 mW | 28.82 mW |
| mailbox glue + 2x firmware_rom (RAM dropped) | 40.63 mW | 81.26 mW |
| firmware_rom (each) | 14.81 mW | 29.62 mW |
| full OpenTitan usbdev (2 KiB packet RAM as flops) | - | 732.87 mW |

Light-SoC digital core (boundary + bridge + mailbox incl. both ROMs) sums to
~77 mW at 24 MHz / ~153 mW at 48 MHz before MMIO glue, pads/PHY, SRAM macro
power and any activity calibration. The full `usbdev` figure is dominated by
the packet RAM mapped to flops at default activity - one more reason to
prefer the two-endpoint PE over full usbdev. Evidence: self-describing
`soc/evidence/power-<block>-<MHz>-tt_025C_3v30.{rpt,json}` (netlist and
Liberty hashes inside); stamped runs under `soc/reports/`.

The same screen on gf180mcu_fd_sc_mcu9t5v0 (`--scl`, same default activity,
TT 3.3V) is uniformly higher: boundary 29.32/58.64 mW, usb_u2f_bridge
18.86/37.72 mW, mailbox incl. both ROMs 60.78/121.56 mW, firmware_rom
23.11/46.21 mW each, full usbdev 858.6 mW @48 MHz. The light-SoC digital
core sums to ~109 mW @24 MHz / ~218 mW @48 MHz - a x1.42 power cost over
7t for x1.25 area and ~18% more SS frequency that still misses 24 MHz.
Evidence: `gf180mcu_fd_sc_mcu9t5v0/power-*`.

## Evidence provenance and portability

Evidence is a retained measurement snapshot, not a claim that every local build
artifact is versioned. Absolute `/Users/zxy/OpenDonz` paths in manifests, stack
frames and size output identify the original measurement workspace; relocate
that prefix to the new checkout when checking hashes. `/nix/store` command paths
and compiler installation paths record the measured tool environment, not a
required installation location. Use PATH and documented environment overrides
for rebuilding; tool versions may change ELF bytes and require new ROM mapping.
The firmware `crypto-upstream.json` and `history/micro-ecc/` describe the former
failed backend only, not current Mbed TLS qualification. Historical FAIL remains
FAIL. Public scalar/nonce values in qualification evidence are synthetic or
published RFC vectors, never device credentials. No attestation private key is
provisioned. Vendor source, Python dependencies and generated builds are ignored.

Rebuild prerequisites: Python 3.12+ for bootstrap tar extraction filtering; the
locked OpenTitan checkout, firmware bootstrap exports, P0 locked Liberty setup
(`p0/README.md`), LLVM/LLD and Nix Verilator/Yosys/slang. Install requirements
from each scope before exporting. `soc/measure.py rom` generates the ROM and
maps it; the other measurement targets plus `soc/report.py` rebuild resource
snapshots. The report copies current build outputs: rerun execution/crypto tests
first when replacing those snapshots. Existing mapped-area snapshots remain
pre-layout measurements; the USB bridge and mailbox glue are now mapped
(`soc/evidence/bridge-*`, `mailbox-*`), and full OpenTitan `soc_usb_top`
integration is measured (`soc/evidence/usb_top-*`, `capacity.json`
`integrated_um2`). Ibex pre-layout placement STA and a default-activity power
screen are now measured (sections above); a routed floorplan remains pending.

Evidence text whitespace is normalized for Git review. The SRAM LEF has only
trailing blank lines removed; its capacity SHA256 records the retained file.
