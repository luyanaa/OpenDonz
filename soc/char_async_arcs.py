#!/usr/bin/env python3
"""Characterize recovery/removal/min_pulse_width arcs for the async pins (RN, SN)
of gf180mcu_as_sc_mcu7t3v3__dfsrtp_2 and splice them into local Liberty copies.

Why: the audited/repaired third-party 3.3V library (docs/plan.md S17) ships
CLK->Q / setup / hold / clock-min-pulse-width data but ZERO
recovery/removal/min_pulse_width arcs on the async pins, so the 1678+ async
resets in the mapped netlists have no Liberty-verified async timing. This
script measures those arcs at SPICE level and adds them to the Liberty.

Method (mirrors the lctime conventions used to build the shipped library,
https://codeberg.org/TholinVali/lctime, verified by re-measuring shipped
setup_rising values - see --phase calibrate):
- ngspice 44.2 transient on the post-extraction netlist (34 MOSFETs + ~150
  parasitic C + ~17 extracted R): magic extraction of the cell layout with
  extresist on and cthresh 0 - the exact sequence of the library's
  utils/characterize.sh, which is how the shipped tables were made. The clean
  merged-SPICE subckt calibrates ~10% (ss) / ~32% (tt) fast; --no-pex switches
  back to it for debugging. PDK models from PDK_ROOT (sm141064 sections).
- Stimulus: linear full-swing PWL ramps whose 0->VDD time equals the table
  slew index (lctime convention; input_threshold 50%, so a rising edge with
  slew S has its 50% crossing at the nominal time and spans +/-S/2).
- Constraints follow the library's own pushout definition: the boundary where
  the observed delay exceeds the clean-reference delay by 10 ps
  (lctime max_pushout_time). Removal uses the hard reset-wins/capture-wins
  boundary (no delay observable exists); min_pulse_width uses the same
  pushout definition as the shipped CLK min_pulse_width scalars plus a solid
  final-state requirement, and is reported as a conservative scalar (max over
  the slew grid), mirroring the fab fd library's scalar style.
- Tables are (related CLK slew x constrained async slew) = 3x7, reusing the
  library's own index grids, emitted inside pin(RN)/pin(SN) with
  rise_constraint (release edge is rising for active-low RN/SN) - the same
  group shape as gf180mcu_fd_sc_mcu7t5v0__dffrnq_1.

Phases (run in order; results checkpoint to <workdir>/<corner>.json):
  calibrate   reproduce shipped setup_rising on D at 3 grid points
  characterize  measure recovery/removal (3x7 each) + min_pulse_width (7 each)
  emit        write Liberty fragments + full patched Liberty copies
  patch       splice groups into the /grid Liberty (in place, with .bak)
  validate    OpenSTA parse + recovery/removal/min_pulse_width check test

All results are pre-layout characterization data, not signoff.
"""
import argparse
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import (FIRST_COMPLETED, ThreadPoolExecutor, wait)

LIB_ROOT = pathlib.Path('/grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3')
LIB_DIR = LIB_ROOT / 'pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lib'
SPICE_MERGED = LIB_ROOT / 'pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/spice/gf180mcu_as_sc_mcu7t3v3.spice'
PDK_ROOT = pathlib.Path(os.environ.get(
    'PDK_ROOT',
    '/home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD'))
DESIGN = PDK_ROOT / 'libs.tech/ngspice/design.ngspice'
MODELS = PDK_ROOT / 'libs.tech/ngspice/sm141064.ngspice'
NGSPICE = '/usr/bin/ngspice'
OPENSTA = '/nix/store/g119ksxxjhq190g79gkbqbpbg9zmvp0m-opensta/bin/sta'

CELL = 'gf180mcu_as_sc_mcu7t3v3__dfsrtp_2'
CORNERS = {
    'ss': dict(lib=LIB_DIR / f'{CELL.split("__")[0]}__ss_125C_3v00.lib',
               section='ss', vdd=3.0, temp=125, cond='ss_125C_3v00'),
    'tt': dict(lib=LIB_DIR / f'{CELL.split("__")[0]}__tt_025C_3v30.lib',
               section='typical', vdd=3.3, temp=25, cond='tt_025C_3v30'),
}
CLK_SLEWS = [0.01, 0.5, 1.0]           # index_1: related (CLK) transition
ASYNC_SLEWS = [0.01, 0.02, 0.04, 0.09, 0.2, 0.45, 1.0]  # index_2: constrained
PUSHOUT = 0.010                          # ns; lctime max_pushout_time
TSTEP = 0.010                            # ns; validated 0.04 ps vs 1 ps cap
SETTLE = 6.0                             # ns observation window after stimulus
OBS_MID = 4.0                            # ns second (earlier) observation point
BISECT_TOL = 0.002                       # ns
Q_LOAD_PF = 0.0                          # pF on Q for async arcs: lctime
                                         # measures flop constraints at zero
                                         # output load (fork flipflop.py),
                                         # which is how the shipped setup
                                         # tables verify; the extracted
                                         # netlist already carries Q's
                                         # parasitic caps (cthresh 0).
CELL_PORTS = 'VDD VNW VPW VSS CLK Q RN SN D'
SUBCKT = {'path': None}   # set by prepare_netlist; deck includes use it
LIB_REF = LIB_ROOT / 'pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3'
MAG = LIB_REF / 'mag' / f'{CELL}.mag'
MAGICRC = LIB_REF / 'automated.magicrc'
# Exact extraction sequence of utils/characterize.sh - the flow that produced
# the shipped Liberty tables: all parasitic caps (cthresh 0) + extracted
# resistors (extresist on), LVS-style netlist.
MAGIC_EXTRACT = ('extract all;ext2sim labels on;ext2sim;extresist tolerance 10;'
                 'extresist;ext2spice lvs;ext2spice cthresh 0;'
                 'ext2spice extresist on;ext2spice;quit')

# ---------------------------------------------------------------- decks


def pwl(points):
    # Guard: PWL times must be strictly increasing or ngspice behavior is
    # undefined. Clamp ramp durations so overlapping/degenerate edges stay
    # monotonic while preserving the 50% crossing times (= the semantics).
    pts, tprev = [], None
    for t, v in points:
        if tprev is not None and t <= tprev:
            t = tprev + 1e-9  # 1 fs epsilon in ns
        pts.append((t, v))
        tprev = t
    return 'PWL(' + ' '.join(f'{t:.9f}n {v:.6f}' for t, v in pts) + ')'


def rise(t50, s, v):   # 0 -> v, 50% crossing at t50, full-swing time s
    s = min(s, 2.0 * t50)  # keep t50 - s/2 >= 0
    return pwl([(0.0, 0.0), (t50 - s / 2, 0.0), (t50 + s / 2, v), (1e6, v)])


def fall(t50, s, v):   # v -> 0
    s = min(s, 2.0 * t50)
    return pwl([(0.0, v), (t50 - s / 2, v), (t50 + s / 2, 0.0), (1e6, 0.0)])


def low_pulse(t_fall50, t_rise50, s, v):  # v -> 0 -> v (active-low assert)
    w = t_rise50 - t_fall50
    s = min(s, w)  # width < slew would make fall/rise ramps overlap
    return pwl([(0.0, v), (t_fall50 - s / 2, v), (t_fall50 + s / 2, 0.0),
                (t_rise50 - s / 2, 0.0), (t_rise50 + s / 2, v), (1e6, v)])


def deck_head(corner, workdir):
    c = CORNERS[corner]
    sub = SUBCKT['path'] or (workdir / 'dfsrtp_2.spice')
    return f'''* {CELL} async-arc characterization, corner {corner} ({c['cond']})
.include {DESIGN}
.lib '{MODELS}' {c['section']}
.option TEMP={c['temp']}
.include {sub}
Vvdd VDD 0 {c['vdd']}
Vvnw VNW 0 {c['vdd']}
Vvpw VPW 0 0
Vvss VSS 0 0
'''


def meas_lines(corner, qedge, tobs, tobs_mid, trig, trig_edge='RISE'):
    """qedge: 'RISE' or 'FALL' (the observed Q transition); trig: TRIG source;
    trig_edge: the stimulus edge to trigger on (CLK rise for recovery arcs,
    async-pin FALL for min_pulse_width - the assert edge of the low pulse)."""
    v = CORNERS[corner]['vdd'] / 2
    cq = f'CQ Q 0 {Q_LOAD_PF}p\n' if Q_LOAD_PF else ''
    return f'''{cq}.tran {TSTEP}n {tobs + 0.5:.6f}n
.meas tran td TRIG v({trig}) VAL={v:.4f} {trig_edge}=1 TARG v(Q) VAL={v:.4f} {qedge}=1
.meas tran q_end FIND v(Q) AT={tobs:.6f}n
.meas tran q_mid FIND v(Q) AT={tobs_mid:.6f}n
X1 {CELL_PORTS} {CELL}
.end
'''


def deck_recovery(corner, workdir, pin, s_a, s_k, delta):
    """Async release (rising) at t1=5, CLK rising at t1+delta; capture must win.
    RN: D=VDD, expect Q -> high. SN: D=0, expect Q -> low."""
    c = CORNERS[corner]
    t1, t2 = 5.0, 5.0 + delta
    tobs = t2 + SETTLE
    if pin == 'RN':
        vsrc = f'VD D 0 {c["vdd"]}\nVSN SN 0 {c["vdd"]}\nVRN RN 0 {rise(t1, s_a, c["vdd"])}\n'
        qedge, trig, pass_hi = 'RISE', 'CLK', True
    else:
        vsrc = f'VD D 0 0\nVRN RN 0 {c["vdd"]}\nVSN SN 0 {rise(t1, s_a, c["vdd"])}\n'
        qedge, trig, pass_hi = 'FALL', 'CLK', False
    return (deck_head(corner, workdir) + vsrc
            + f'VCLK CLK 0 {rise(t2, s_k, c["vdd"])}\n'
            + meas_lines(corner, qedge, tobs, tobs - OBS_MID, trig)), pass_hi


def deck_removal(corner, workdir, pin, s_a, s_k, delta_r):
    """CLK rising at tk=5, async release at tk+delta_r; async state must win.
    RN: Q must stay low. SN: Q must stay high. No td needed."""
    c = CORNERS[corner]
    tk, tr = 5.0, 5.0 + delta_r
    tobs = max(tk, tr) + SETTLE
    if pin == 'RN':
        vsrc = (f'VD D 0 {c["vdd"]}\nVSN SN 0 {c["vdd"]}\n'
                f'VRN RN 0 {rise(tr, s_a, c["vdd"])}\n')
        pass_hi = False
    else:
        vsrc = (f'VD D 0 0\nVRN RN 0 {c["vdd"]}\n'
                f'VSN SN 0 {rise(tr, s_a, c["vdd"])}\n')
        pass_hi = True
    head = deck_head(corner, workdir) + vsrc + f'VCLK CLK 0 {rise(tk, s_k, c["vdd"])}\n'
    v = c['vdd']
    return head + f'''CQ Q 0 {Q_LOAD_PF}p
.tran {TSTEP}n {tobs + 0.5:.6f}n
.meas tran q_end FIND v(Q) AT={tobs:.6f}n
.meas tran q_mid FIND v(Q) AT={tobs - OBS_MID:.6f}n
X1 {CELL_PORTS} {CELL}
.end
''', pass_hi


def deck_mpw(corner, workdir, pin, s_a, width):
    """Preload opposite state via the other async pin, then a low pulse of
    `width` (50%-to-50%) at t=5; the async state must win after the pulse.
    RN: Q ends low (reset). SN: Q ends high (preset)."""
    c = CORNERS[corner]
    ta, w = 5.0, width
    tobs = ta + w + SETTLE
    if pin == 'RN':
        vsrc = (f'VD D 0 {c["vdd"]}\nVSN SN 0 {rise(3.0, s_a, c["vdd"])}\n'
                f'VRN RN 0 {low_pulse(ta, ta + w, s_a, c["vdd"])}\n')
        qedge, pass_hi = 'FALL', False
    else:
        vsrc = (f'VD D 0 0\nVRN RN 0 {rise(3.0, s_a, c["vdd"])}\n'
                f'VSN SN 0 {low_pulse(ta, ta + w, s_a, c["vdd"])}\n')
        qedge, pass_hi = 'RISE', True
    return (deck_head(corner, workdir) + vsrc + f'VCLK CLK 0 0\n'
            + meas_lines(corner, qedge, tobs, tobs - OBS_MID, pin, 'FALL')), pass_hi


def deck_setup_cal(corner, workdir, s_k, s_d, setup, hold):
    """Port of lctime's get_clock_to_output_delay: init clock pulse, then the
    measurement clock edge at t_e = 4P + max(setup,0); data pulse (rising)
    straddles the edge with 50% crossings at t_e-setup / t_e+hold."""
    c = CORNERS[corner]
    period = max(1.1274, 2 * s_d, 2 * s_k)  # 2x shipped CLK mpw_low (ss)
    t_e = 4 * period + max(setup, 0.0)
    tobs = t_e + 5.0
    v = c['vdd']
    clk = pwl([(0.0, 0.0),
               (period - s_k / 2, 0.0), (period + s_k / 2, v),
               (2 * period - s_k / 2, v), (2 * period + s_k / 2, 0.0),
               (t_e - s_k / 2, 0.0), (t_e + s_k / 2, v), (1e6, v)])
    t_r, t_f = t_e - setup, t_e + hold
    s_eff = min(s_d, max(t_f - t_r, 0.0))  # keep ramps from overlapping
    data = pwl([(0.0, 0.0),
                (t_r - s_eff / 2, 0.0), (t_r + s_eff / 2, v),
                (t_f - s_eff / 2, v), (t_f + s_eff / 2, 0.0), (1e6, 0.0)])
    return f'''* setup calibration {corner} s_k={s_k} s_d={s_d} su={setup} h={hold}
''' + deck_head(corner, workdir) + f'''VD D 0 {data}
VRN RN 0 {v}
VSN SN 0 {v}
VCLK CLK 0 {clk}
.tran {TSTEP}n {tobs + 0.5:.6f}n
.meas tran td TRIG v(CLK) VAL={v / 2:.4f} RISE=2 TARG v(Q) VAL={v / 2:.4f} RISE=1
X1 {CELL_PORTS} {CELL}
.end
'''

# ---------------------------------------------------------------- ngspice


_MEAS_RE = re.compile(r'^(\w+)\s*=\s*([-\d.eE+]+)', re.M)


def run_deck(text, path, workdir, need=(), timeout=900):
    """Run one deck. `need` lists meas keys whose ABSENCE means the run itself
    broke (q_end/q_mid are FIND-AT measurements: they print whenever the sim
    reached tstop). A missing `td` is NOT an error - it means the edge was
    never crossed (legitimate timing failure at that bisection point)."""
    path.write_text(text)
    env = {'HOME': str(workdir / 'home'), 'PATH': '/usr/bin:/bin'}
    (workdir / 'home').mkdir(exist_ok=True)
    t0 = time.time()
    try:
        p = subprocess.run([NGSPICE, '-b', str(path)], capture_output=True,
                           text=True, timeout=timeout, env=env, cwd=str(workdir))
    except subprocess.TimeoutExpired:
        return {'td': None, 'q_end': None, 'q_mid': None,
                'wall': time.time() - t0, 'error': 'timeout'}
    out = p.stdout + p.stderr
    if p.returncode != 0 and 'aborted' in out.lower():
        (path.parent / (path.name + '.failed')).write_text(out[-8000:])
        return {'td': None, 'q_end': None, 'q_mid': None,
                'wall': time.time() - t0, 'error': f'ngspice exit {p.returncode}'}
    # .meas prints td in SECONDS; normalize to ns (the Liberty time unit).
    res = {'td': None, 'q_end': None, 'q_mid': None, 'wall': time.time() - t0}
    for k, val in _MEAS_RE.findall(out):
        if k in res and res[k] is None:
            res[k] = float(val) * 1e9 if k == 'td' else float(val)
    if any(res[k] is None for k in need):
        (path.parent / (path.name + '.failed')).write_text(out[-8000:])
        res['error'] = f'missing meas from {{{",".join(need)}}}'
    # Observability (2026-12-06): one atomic CSV line per probe, so a silent
    # consumer is diagnosable from the filesystem alone. ngspice stdout is
    # otherwise captured in-memory only and lost if the driver wedges.
    try:
        row = (f'{path.name},{res["wall"]:.1f},{p.returncode},{res["td"]},'
               f'{res["q_mid"]},{res["q_end"]},{res.get("error") or ""}\n')
        fd = os.open(str(workdir / 'measlog.csv'),
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        try:
            os.write(fd, row.encode())
        finally:
            os.close(fd)
    except Exception:
        pass
    return res


def solid(res, corner, high):
    """Q solidly at the expected logic level at both observations."""
    v = CORNERS[corner]['vdd']
    if res['q_end'] is None or res['q_mid'] is None:
        return False
    return (res['q_end'] > 0.9 * v and res['q_mid'] > 0.9 * v) if high else \
           (res['q_end'] < 0.1 * v and res['q_mid'] < 0.1 * v)

# ---------------------------------------------------------------- measurements


def iter_completed(futs):
    """Yield futures as they finish, without the stdlib as_completed
    collector thread (which wedges on cpython 3.14.x conda-forge, observed
    2026-12-05: main thread stuck in ThreadHandle_join while results pile
    up unconsumed)."""
    pending = set(futs)
    while pending:
        done, pending = wait(pending, return_when=FIRST_COMPLETED)
        for f in done:
            yield f


def checked(r, ctx):
    """A broken ngspice run must abort the grid point loudly, not fake a
    timing failure inside the bisection."""
    if r.get('error'):
        raise RuntimeError(f'{ctx}: {r["error"]}')
    return r


def measure_recovery_point(corner, workdir, pin, s_a, s_k, tag):
    """Pushout bisection: reference delay at delta=3.0, boundary where
    td > d_ref + PUSHOUT or capture stops being solid."""
    ref_deck, pass_hi = deck_recovery(corner, workdir, pin, s_a, s_k, 3.0)
    ref = checked(run_deck(ref_deck, workdir / f'{tag}-ref.spice', workdir,
                           need=('q_end', 'q_mid')), f'{tag} ref')
    if ref['td'] is None or not solid(ref, corner, pass_hi):
        return None, [dict(delta=3.0, res=ref, note='reference failed')]
    d_ref = ref['td']
    trace = [dict(delta=3.0, td=ref['td'])]

    def ok(delta):
        deck, _ = deck_recovery(corner, workdir, pin, s_a, s_k, delta)
        r = checked(run_deck(deck, workdir / f'{tag}-{delta:.4f}.spice',
                             workdir, need=('q_end', 'q_mid')), f'{tag} {delta}')
        good = solid(r, corner, pass_hi) and r['td'] is not None \
            and r['td'] <= d_ref + PUSHOUT
        trace.append(dict(delta=delta, td=r['td'], q_end=r['q_end'], ok=good))
        return good

    # Probes (2026-12-05) show this cell's recovery boundary is NEGATIVE for
    # slow CLK (clean capture with release up to ~0.25 ns after the 50%
    # point at s_k=0.5; fails by -0.7). Liberty allows negative constraint
    # values (fd tables contain them too), so bisect well below zero.
    lo, hi = -1.2, 3.0
    if ok(lo):
        return lo, trace + [dict(note='lower bound passes')]
    # Noise-capped bisection: near the metastable boundary the pass/fail
    # response is not monotone (solid() flaps within a ~2-5 ps band), which
    # breaks strict bracketing and can livelock (observed 2026-12-05 on
    # recovery-SN: infinite refinement below BISECT_TOL). Cap iterations;
    # on exhaustion report hi + 10 ps, the conservative direction for a
    # recovery constraint (larger required separation).
    it = 0
    while hi - lo > BISECT_TOL and it < 20:
        it += 1
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    if hi - lo > BISECT_TOL:
        trace.append(dict(note=f'noiseband non-convergence after {it} iters; '
                               f'reporting hi+0.010 conservative'))
        hi = hi + 0.010
    return hi, trace + [dict(d_ref=d_ref)]


def measure_removal_point(corner, workdir, pin, s_a, s_k, tag):
    """Hard bisection: smallest release offset after the CLK edge where the
    async state still wins (release earlier = capture wins)."""
    trace = []

    def ok(delta_r):
        deck, pass_hi = deck_removal(corner, workdir, pin, s_a, s_k, delta_r)
        r = checked(run_deck(deck, workdir / f'{tag}-{delta_r:+.4f}.spice',
                             workdir, need=('q_end', 'q_mid')),
                    f'{tag} {delta_r:+.4f}')
        good = solid(r, corner, pass_hi)
        trace.append(dict(delta_r=delta_r, q_end=r['q_end'], ok=good))
        return good

    # The removal boundary sits well after the edge for this cell (data can
    # still win with release ~0.4 ns after the edge at s_k=0.5; reset sticks
    # by +4.0). 6.0 gives margin for the slowest CLK slew.
    lo, hi = -1.0, 6.0
    if ok(lo):
        return lo, trace + [dict(note='lower bound passes')]
    if not ok(hi):
        return None, trace + [dict(note='upper bound fails')]
    it = 0
    while hi - lo > BISECT_TOL and it < 20:
        it += 1
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    if hi - lo > BISECT_TOL:
        trace.append(dict(note=f'noiseband non-convergence after {it} iters; '
                               f'reporting hi+0.010 conservative'))
        hi = hi + 0.010
    return hi, trace


def measure_mpw_point(corner, workdir, pin, s_a, tag):
    """Pushout+state bisection on the active-low pulse width (50%-50%),
    reference width 4.0 ns."""
    ref_deck, pass_hi = deck_mpw(corner, workdir, pin, s_a, 4.0)
    ref = run_deck(ref_deck, workdir / f'{tag}-ref.spice', workdir)
    if ref['td'] is None or not solid(ref, corner, pass_hi):
        return None, [dict(width=4.0, res=ref, note='reference failed')]
    d_ref = ref['td']
    trace = [dict(width=4.0, td=ref['td'])]

    def ok(w):
        deck, _ = deck_mpw(corner, workdir, pin, s_a, w)
        r = checked(run_deck(deck, workdir / f'{tag}-{w:.4f}.spice', workdir,
                             need=('q_end', 'q_mid')), f'{tag} {w:.4f}')
        good = solid(r, corner, pass_hi) and r['td'] is not None \
            and r['td'] <= d_ref + PUSHOUT
        trace.append(dict(width=w, td=r['td'], q_end=r['q_end'], ok=good))
        return good

    lo, hi = 0.02, 4.0
    if ok(lo):
        return lo, trace + [dict(note='lower bound passes')]
    it = 0
    while hi - lo > BISECT_TOL and it < 20:
        it += 1
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    if hi - lo > BISECT_TOL:
        trace.append(dict(note=f'noiseband non-convergence after {it} iters; '
                               f'reporting hi+0.010 conservative'))
        hi = hi + 0.010
    return hi, trace + [dict(d_ref=d_ref)]


def measure_setup_cal(corner, workdir, s_k, s_d, tag):
    """Port of lctime find_min_data_delay + find_min_setup (rising data):
    returns (setup_boundary, d_min, trace). Compare against the shipped
    setup_rise_constraint table."""
    trace = []

    def delay(su, ho):
        deck = deck_setup_cal(corner, workdir, s_k, s_d, su, ho)
        r = checked(run_deck(deck, workdir / f'{tag}-su{su:+.4f}-h{ho:.4f}.spice',
                             workdir), f'{tag} su={su:+.4f}')
        trace.append(dict(setup=su, hold=ho, td=r['td']))
        return r['td']

    # Growth start: d_min is the asymptotic clean-capture delay, so starting
    # above the largest expected setup (~0.45 ns) only saves iterations.
    su = ho = max(s_d, 0.5)
    prev, d_min = None, None
    while True:
        d = delay(su, ho)
        if prev is not None and d is not None and abs(d - prev) < 1e-3:
            d_min = d
            break
        su, ho, prev = su * 1.25, ho * 1.25, d
        assert su < 100, 'find_min_data_delay did not converge'
    hold_fix = 8 * ho
    max_delay = d_min + PUSHOUT

    def f(x):
        d = delay(x, hold_fix)
        return math.inf if d is None else d - max_delay

    lo = -hold_fix
    hi = su
    assert f(lo) > 0, 'setup lower bound captures?'
    grow = 0
    while not f(hi) < 0:
        hi *= 1.5
        grow += 1
        assert grow < 40
    while hi - lo > BISECT_TOL:
        mid = (lo + hi) / 2
        if f(mid) > 0:
            lo = mid
        else:
            hi = mid
    return hi, d_min, trace

# ---------------------------------------------------------------- liberty


def fmt(v):
    return f'{v:.6f}'


def emit_constraint(timing_type, table, related):
    """table[i][j]: value at CLK slew i (index_1) x async slew j (index_2)."""
    idx1 = ', '.join(fmt(s) for s in CLK_SLEWS)
    idx2 = ', '.join(fmt(s) for s in ASYNC_SLEWS)
    rows = ',\n'.join('            "' + ', '.join(fmt(v) for v in row) + '"'
                      for row in table)
    return f'''      timing () {{
        timing_type : {timing_type};
        related_pin : "{related}";
        rise_constraint (setup_template_3x7) {{
          index_1 ( \\
            "{idx1}" \\
          );
          index_2 ( \\
            "{idx2}" \\
          );
          values ( \\
{rows} \\
          );
        }}
      }}
'''


def emit_mpw(pin, value):
    return f'''      timing () {{
        related_pin : "{pin}";
        timing_type : min_pulse_width;
        fall_constraint (scalar) {{
          values ("{fmt(value)}");
        }}
      }}
'''


def find_pin_block(text, cell_name, pin):
    """Return (start, end) char offsets of `pin (X) { ... }` inside the cell.
    Brace-aware; ignores braces inside double-quoted strings."""
    cstart = text.find(f'cell ({cell_name}) {{')
    assert cstart >= 0, f'cell {cell_name} not found'
    pstart = text.find(f'pin ({pin}) {{', cstart)
    assert pstart >= 0, f'pin {pin} not found in {cell_name}'
    i, depth, in_str = pstart + text[pstart:].find('{'), 0, False
    while True:
        ch = text[i]
        if in_str:
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return pstart, i + 1
        i += 1


def build_patched_lib(corner, results, out_path):
    """Insert the measured timing groups into pin(RN)/pin(SN) of the corner
    Liberty and write the full patched copy to out_path."""
    src = CORNERS[corner]['lib'].read_text()
    cell_name = CELL
    r = results['arcs']
    for pin in ('RN', 'SN'):
        missing = [f'{kind}/{sk}_{sa}'
                   for kind in ('recovery', 'removal')
                   for sk in CLK_SLEWS for sa in ASYNC_SLEWS
                   if r[pin][kind].get(f'{sk}_{sa}') is None]
        if r[pin]['min_pulse_width'] is None:
            missing.append('min_pulse_width')
        assert not missing, f'{corner} {pin}: missing measurements {missing}'
        table_rec = [[r[pin]['recovery'][f'{sk}_{sa}'] for sa in ASYNC_SLEWS]
                     for sk in CLK_SLEWS]
        table_rem = [[r[pin]['removal'][f'{sk}_{sa}'] for sa in ASYNC_SLEWS]
                     for sk in CLK_SLEWS]
        frag = (emit_constraint('recovery_rising', table_rec, 'CLK')
                + emit_constraint('removal_rising', table_rem, 'CLK')
                + emit_mpw(pin, r[pin]['min_pulse_width']))
        s, e = find_pin_block(src, cell_name, pin)
        assert 'recovery_rising' not in src[s:e], \
            f'{corner} {pin} already patched'
        # Insert before the pin block's closing-brace line, keeping the
        # original line structure and indentation intact.
        line_start = src.rfind('\n', s, e - 1) + 1
        src = src[:line_start] + frag + src[line_start:]
    out_path.write_text(src)
    return out_path

# ---------------------------------------------------------------- phases


def load_results(workdir, corner):
    p = workdir / f'{corner}.json'
    if p.exists():
        return json.loads(p.read_text())
    return {'arcs': {pin: {'recovery': {}, 'removal': {}, 'min_pulse_width': None}
                     for pin in ('RN', 'SN')},
            'traces': {}}


def save_results(workdir, corner, results):
    (workdir / f'{corner}.json').write_text(json.dumps(results, indent=1))


def extract_subckt(workdir):
    text = SPICE_MERGED.read_text()
    m = re.search(r'^\.subckt ' + re.escape(CELL) + r' .*?^\.ends',
                  text, re.M | re.S)
    assert m, 'dfsrtp_2 subckt not found in merged SPICE'
    p = workdir / 'dfsrtp_2.spice'
    p.write_text(m.group(0) + '\n')
    SUBCKT['path'] = p


def extract_pex(workdir):
    """Reproduce the shipped-table netlist: magic extraction of the cell
    layout (characterize.sh sequence, MAGIC_EXTRACT) with all parasitic caps
    and extracted resistors. The clean merged-SPICE subckt calibrates ~10%
    (ss) / ~32% (tt) fast against the shipped setup tables; the extracted
    netlist is the shipped convention. Caches an existing pex/<CELL>.spice."""
    p = workdir / 'pex'
    p.mkdir(exist_ok=True)
    spice = p / f'{CELL}.spice'
    if not spice.exists():
        assert MAG.exists() and MAGICRC.exists(), 'cell .mag/magicrc not found'
        shutil.copy2(MAG, p / f'{CELL}.mag')
        root = os.environ.get('PDK_ROOT')
        if not root:
            root = str(PDK_ROOT.parent) if PDK_ROOT.name == 'gf180mcuD' \
                else str(PDK_ROOT)
        env = dict(os.environ, PDK_ROOT=root, PDK='gf180mcuD')
        with (p / 'extract.log').open('w') as log:
            subprocess.run(['magic', '-noconsole', '-rcfile', str(MAGICRC),
                            '-dnull', f'{CELL}.mag'],
                           cwd=p, env=env, input=MAGIC_EXTRACT + '\n',
                           text=True, timeout=900, stdout=log,
                           stderr=subprocess.STDOUT)
    text = spice.read_text()
    nc = sum(1 for l in text.splitlines() if l.startswith('C'))
    nr = sum(1 for l in text.splitlines() if l.startswith('R'))
    assert f'.subckt {CELL} ' in text and nc > 0 and nr > 0, \
        'extracted netlist lacks subckt/parasitics (see pex/extract.log)'
    SUBCKT['path'] = spice


def prepare_netlist(args, workdir):
    """Pick the netlist per --pex/--no-pex and guard the workdir against
    mixing results measured on different netlists."""
    (extract_pex if args.pex else extract_subckt)(workdir)
    import hashlib
    rec = dict(mode='pex' if args.pex else 'clean',
               path=str(SUBCKT['path']),
               sha256=hashlib.sha256(
                   SUBCKT['path'].read_bytes()).hexdigest())
    marker = workdir / 'netlist.json'
    if marker.exists():
        old = json.loads(marker.read_text())
        assert old.get('mode') == rec['mode'], (
            f"workdir holds '{old.get('mode')}' results; refusing to mix "
            f"'{rec['mode']}' - use a fresh --workdir or archive the old run")
    else:
        marker.write_text(json.dumps(rec, indent=1))


def phase_calibrate(args, workdir):
    prepare_netlist(args, workdir)
    # Verified against the shipped setup_rising rise_constraint tables
    # (ss L1130-1160, tt same cell/pin) on 2026-12-05.
    shipped = {'ss': {(0.01, 0.01): 0.413516, (0.5, 0.09): 0.366529,
                      (1.0, 1.0): 0.435941},
               'tt': {(0.01, 0.01): 0.292958, (0.5, 0.09): 0.254620,
                      (1.0, 1.0): 0.318651}}
    pts = [(c, sk, sd) for c in args.corner
           for (sk, sd) in [(0.01, 0.01), (0.5, 0.09), (1.0, 1.0)]]
    for c, _, _ in pts:
        (workdir / c).mkdir(exist_ok=True)

    def do(p):
        corner, s_k, s_d = p
        tag = f'cal-{corner}-{s_k}-{s_d}'
        val, d_min, trace = measure_setup_cal(corner, workdir / corner,
                                              s_k, s_d, tag)
        (workdir / corner / f'{tag}-trace.json').write_text(
            json.dumps(trace, indent=1))
        return p, val, d_min

    out = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for fut in iter_completed([ex.submit(do, p) for p in pts]):
            (corner, s_k, s_d), val, d_min = fut.result()
            ship = shipped[corner][(s_k, s_d)]
            out[f'{corner}_{s_k}_{s_d}'] = dict(
                measured_ns=round(val, 6), shipped_ns=ship,
                d_min_ns=round(d_min, 6),
                delta_ps=round((val - ship) * 1000, 2))
            print(f'cal {corner} CLK={s_k} D={s_d}: measured {val:.4f} ns, '
                  f'shipped {ship} ns, delta {1000 * (val - ship):+.1f} ps',
                  flush=True)
    (workdir / 'calibration.json').write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def phase_characterize(args, workdir):
    prepare_netlist(args, workdir)
    tasks = []
    for corner in args.corner:
        results = load_results(workdir, corner)
        cwork = workdir / corner
        cwork.mkdir(exist_ok=True)
        for pin in ('RN', 'SN'):
            for s_k in CLK_SLEWS:
                for s_a in ASYNC_SLEWS:
                    key = f'{s_k}_{s_a}'
                    if results['arcs'][pin]['recovery'].get(key) is None:
                        tasks.append(('recovery', corner, pin, s_a, s_k, key))
                    if results['arcs'][pin]['removal'].get(key) is None:
                        tasks.append(('removal', corner, pin, s_a, s_k, key))
            sweep = results['arcs'][pin].get('mpw_sweep') or {}
            for s_a in ASYNC_SLEWS:
                if sweep.get(f'{s_a}') is None:
                    tasks.append(('mpw', corner, pin, s_a, None, f'{s_a}'))
    n_total = len(tasks)
    print(f'{n_total} grid points to measure', flush=True)

    def do(t):
        kind, corner, pin, s_a, s_k, key = t
        cwork = workdir / corner
        tag = f'{kind}-{pin}-{key}'
        try:
            if kind == 'recovery':
                v, trace = measure_recovery_point(corner, cwork, pin,
                                                  s_a, s_k, tag)
            elif kind == 'removal':
                v, trace = measure_removal_point(corner, cwork, pin,
                                                 s_a, s_k, tag)
            else:
                v, trace = measure_mpw_point(corner, cwork, pin, s_a, tag)
        except Exception as e:  # broken run: record loudly, never fake data
            return t, None, [dict(note=f'ERROR: {e}')]
        return t, v, trace

    done_ct = {'i': 0}
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for fut in iter_completed([ex.submit(do, t) for t in tasks]):
            # Hardening (2026-12-06): any writeback failure must print loudly
            # and CONTINUE consuming. The pre-fix shape let one KeyError kill
            # the consumer at iteration zero while workers ground through the
            # whole queue unconsumed (py-spy evidence: done_ct={'i': 0}, main
            # thread parked in Executor.__exit__ shutdown/join).
            try:
                t, v, trace = fut.result()
                kind, corner, pin, s_a, s_k, key = t
                results = load_results(workdir, corner)
                if kind == 'mpw':
                    results['traces'][f'mpw-{pin}-{key}'] = trace
                    sweep = results['arcs'][pin].get('mpw_sweep') or {}
                    sweep[key] = v
                    results['arcs'][pin]['mpw_sweep'] = sweep
                    vals = [sweep.get(f'{s}') for s in ASYNC_SLEWS]
                    if all(x is not None for x in vals):
                        results['arcs'][pin]['min_pulse_width'] = max(vals)
                else:
                    results['arcs'][pin][kind][key] = v
                    results['traces'][f'{kind}-{pin}-{key}'] = trace[-12:]
                save_results(workdir, corner, results)
                done_ct['i'] += 1
                status = 'ERROR' if v is None else f'{v:.6f}' \
                    if isinstance(v, float) else v
                print(f'[{done_ct["i"]}/{n_total}] {kind} {corner} {pin} '
                      f'{key} -> {status}', flush=True)
            except Exception:
                import traceback
                print('WRITEBACK-ERROR (grid continues):\n'
                      + traceback.format_exc(), flush=True)
    for corner in args.corner:
        r = load_results(workdir, corner)
        for pin in ('RN', 'SN'):
            n_rec = len(r['arcs'][pin]['recovery'])
            n_rem = len(r['arcs'][pin]['removal'])
            print(f'{corner} {pin}: recovery {n_rec}/21, removal {n_rem}/21, '
                  f'mpw {r["arcs"][pin]["min_pulse_width"]}', flush=True)


def phase_emit(args, workdir):
    for corner in args.corner:
        results = load_results(workdir, corner)
        out = workdir / f'{CELL}__{CORNERS[corner]["cond"]}.patched.lib'
        build_patched_lib(corner, results, out)
        print(f'wrote {out}')


def phase_patch(args, workdir):
    import hashlib
    for corner in args.corner:
        results = load_results(workdir, corner)
        target = CORNERS[corner]['lib']
        bak = target.with_suffix('.lib.bak-20261205')
        if not bak.exists():
            shutil.copy2(target, bak)
        before = hashlib.sha256(target.read_bytes()).hexdigest()
        build_patched_lib(corner, results, target)
        after = hashlib.sha256(target.read_bytes()).hexdigest()
        print(f'patched {target}')
        print(f'  sha256 before: {before}')
        print(f'  sha256 after:  {after}')
        print(f'  backup:        {bak}')


def phase_validate(args, workdir):
    for corner in args.corner:
        # Prefer the emitted copy (pre-patch gate); fall back to the /grid lib
        # (post-patch check).
        emitted = workdir / f'{CELL}__{CORNERS[corner]["cond"]}.patched.lib'
        lib = emitted if emitted.exists() else CORNERS[corner]['lib']
        tcl = workdir / f'validate-{corner}.tcl'
        v = workdir / f'validate-{corner}.v'
        v.write_text(f'''module recov_test(input clk, input nr, input d, output q1, q2, q3, q4);
  {CELL} f1 (.CLK(clk), .D(d), .RN(1'b1), .SN(1'b1), .Q(q1));
  {CELL} f2 (.CLK(clk), .D(d), .RN(q1), .SN(1'b1), .Q(q2));
  {CELL} f3 (.CLK(clk), .D(d), .RN(clk), .SN(1'b1), .Q(q3));
  {CELL} f4 (.CLK(clk), .D(d), .RN(nr), .SN(1'b1), .Q(q4));
endmodule
''')
        # Period 1.0 on clk mirrors the proven fd-library capability test.
        # nr gets a 0.3 ns clock: its 0.15 ns low pulse must VIOLATE the
        # patched async min_pulse_width scalar, proving OpenSTA actually uses
        # the new table (verified mechanism 2026-12-05). report_check_types
        # -violators prints the Width table in OpenSTA 2.7.0.
        tcl.write_text(f'''read_liberty {lib}
read_verilog {v}
link_design recov_test
create_clock -name clk -period 1.0 {{clk}}
create_clock -name nrc -period 0.3 {{nr}}
set_input_delay -clock clk 0.1 {{d}}
puts "== recovery/removal =="
report_checks -path_delay min_max -digits 4
puts "== check types (incl. min pulse width) =="
report_check_types -violators -digits 4
exit
''')
        p = subprocess.run([OPENSTA, '-no_init', '-exit', str(tcl)],
                           capture_output=True, text=True)
        out = p.stdout + p.stderr
        (workdir / f'validate-{corner}.log').write_text(out)
        print(f'== validate {corner} ({lib}) ==')
        ok = True
        for pat in ('recovery check', 'removal check', 'f4/RN (low)',
                    'library recovery time', 'library removal time'):
            hit = pat in out
            ok = ok and hit
            print(f'  {pat!r} present: {hit}')
        print(f'  validate {corner}: {"PASS" if ok else "FAIL"}')


def phase_smoke(args, workdir):
    """One deck of each kind at mid-grid params; verifies deck generation,
    ngspice invocation, meas parsing, unit conversion and the PWL clamps."""
    prepare_netlist(args, workdir)
    c = args.corner[0]
    cwork = workdir / c
    cwork.mkdir(exist_ok=True)

    cases = {}

    def add(name, fn):
        cases[name] = fn

    add('recovery_ref', lambda: run_deck(
        deck_recovery(c, cwork, 'RN', 0.09, 0.5, 3.0)[0],
        cwork / 'smoke-recovery-ref.spice', cwork, need=('q_end', 'q_mid')))
    add('recovery_tight', lambda: run_deck(
        deck_recovery(c, cwork, 'RN', 0.09, 0.5, 0.05)[0],
        cwork / 'smoke-recovery-tight.spice', cwork, need=('q_end', 'q_mid')))
    add('removal_late', lambda: run_deck(
        deck_removal(c, cwork, 'RN', 0.09, 0.5, 4.0)[0],
        cwork / 'smoke-removal-late.spice', cwork, need=('q_end', 'q_mid')))
    add('removal_early', lambda: run_deck(
        deck_removal(c, cwork, 'RN', 0.09, 0.5, -1.0)[0],
        cwork / 'smoke-removal-early.spice', cwork, need=('q_end', 'q_mid')))
    add('mpw_ref', lambda: run_deck(
        deck_mpw(c, cwork, 'RN', 0.09, 4.0)[0],
        cwork / 'smoke-mpw-ref.spice', cwork, need=('q_end', 'q_mid')))
    add('mpw_tight', lambda: run_deck(
        deck_mpw(c, cwork, 'RN', 0.09, 0.05)[0],
        cwork / 'smoke-mpw-tight.spice', cwork, need=('q_end', 'q_mid')))
    add('setup_clean', lambda: run_deck(
        deck_setup_cal(c, cwork, 0.5, 0.09, 0.5, 0.5),
        cwork / 'smoke-setup-clean.spice', cwork))

    results = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(fn): n for n, fn in cases.items()}
        for fut in iter_completed(futs):
            results[futs[fut]] = fut.result()

    for n, r in sorted(results.items()):
        print(f'{n}: td={r["td"]} q_mid={r["q_mid"]} q_end={r["q_end"]} '
              f'wall={r["wall"]:.1f}s error={r.get("error")}', flush=True)
    assert not results['recovery_ref'].get('error')
    assert results['recovery_ref']['td'] is not None \
        and solid(results['recovery_ref'], c, True), 'recovery ref must capture'
    assert solid(results['removal_late'], c, False), 'removal late: reset wins'
    assert not solid(results['removal_early'], c, False), \
        'removal early: capture must win (physics direction)'
    assert results['mpw_ref']['td'] is not None \
        and results['mpw_ref']['td'] > 0 \
        and solid(results['mpw_ref'], c, False), 'mpw ref must reset'
    assert not solid(results['mpw_tight'], c, False), \
        'mpw 50ps pulse at 90ps slew must fail (clamp path)'
    assert results['setup_clean']['td'] is not None \
        and results['setup_clean']['td'] > 0, 'setup deck must capture'
    print('SMOKE OK')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--phase', required=True,
                    choices=['smoke', 'calibrate', 'characterize', 'emit',
                             'patch', 'validate'])
    ap.add_argument('--corner', default=['ss'], nargs='+',
                    choices=['ss', 'tt'])
    ap.add_argument('--jobs', type=int, default=6)
    ap.add_argument('--workdir', default='/tmp/opencode/async_char')
    ap.add_argument('--pex', dest='pex', action='store_true', default=True,
                    help='simulate the magic-extracted PEX netlist (default; '
                         'the shipped-table convention)')
    ap.add_argument('--no-pex', dest='pex', action='store_false',
                    help='simulate the clean merged-SPICE subckt (debugging)')
    args = ap.parse_args()
    workdir = pathlib.Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    globals()[f'phase_{args.phase}'](args, workdir)


if __name__ == '__main__':
    main()
