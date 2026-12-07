"""Success criterion 1: the golden model recovers the known RSA amplitude and lag.

What peak-valley RSA actually does with a lagged phase (found while building
this, and why these assertions differ from the plan's first wording):

  RR is shortest at the END of inspiration (+tau). The delayed INSP window only
  contains that beat once L >= tau, and stays containing it for about half a
  breath after. So RSA-vs-L is a step-up-then-plateau, not a peak at tau:
    * the plateau height is ~2A  (amplitude recovery)
    * the knee (first L reaching 90% of the plateau) moves monotonically with
      tau (lag recovery), but not one-for-one: 0.60/0.80/1.00 s for
      tau = 0/0.32/0.64 s, a slope of ~0.6 (IIR delay, hysteresis and beat
      spacing all add margin that shrinks as tau grows).
"""

import pytest

from gen_synthetic import generate
from make_vectors import SCENARIOS, events_to_writes, scenario_writes
from rsa_model import (
    A_CFG0, A_CFG1, A_CTRL, A_RESP, A_RR_HI, A_RR_LO, ADAPTIVE_TAPS, EXP, INSP,
    LagLine, RespPhase, RsaChip, RsaTracker,
)

A = 60
FS = 25


def run(chip, events, lag, h=4, cfg1_extra=0):
    rsas = []
    for addr, data in events_to_writes(events, lag, h | cfg1_extra):
        n = chip.trackers[chip.sel()].count
        chip.write(addr, data)
        t = chip.trackers[chip.sel()]
        if addr == A_RESP and t.count != n:
            rsas.append(t.rsa)
    return rsas


def mean_rsa(events, lag):
    rsas = run(RsaChip(), events, lag)[2:]  # skip start-up breaths
    return sum(rsas) / len(rsas)


def sweep(tau_s):
    events = generate(tau_s=tau_s, rsa_amp=A)
    return events, [mean_rsa(events, lag) for lag in range(32)]


def knee(curve, frac=0.9):
    target = frac * max(curve)
    return next(i for i, v in enumerate(curve) if v >= target)


# ---- algorithm-level claims --------------------------------------------------

@pytest.mark.parametrize("tau_s", [0.0, 0.32])
def test_plateau_recovers_2A(tau_s):
    _, curve = sweep(tau_s)
    assert abs(max(curve) - 2 * A) <= 0.10 * 2 * A, curve


def test_knee_tracks_tau():
    knees = []
    for tau_s in (0.0, 0.32, 0.64):
        _, curve = sweep(tau_s)
        knees.append(knee(curve))
    tau_samples = [0, 8, 16]
    shifts = [k - t for k, t in zip(knees, tau_samples)]
    # knee moves with tau: the offset (margin) stays roughly constant
    assert max(shifts) - min(shifts) <= 6, (knees, shifts)
    assert all(0 <= s <= 16 for s in shifts), (knees, shifts)


def adaptive_knee(tau_s, seed):
    chip = RsaChip(adaptive=True)
    events = generate(tau_s=tau_s, rsa_amp=A, seed=seed, duration_s=180)
    run(chip, events, lag=0, cfg1_extra=0x50)  # adaptive_en + lag_div2
    return chip


@pytest.mark.parametrize("tau_s", [0.0, 0.32, 0.64, 0.96])
def test_adaptive_knee_rule_and_plateau(tau_s):
    chip = adaptive_knee(tau_s, seed=1)
    avgs = [t.avg for t in chip.trackers]
    top = max(avgs)
    assert chip.best_lag == next(i for i, a in enumerate(avgs) if a >= top - (top >> 3))
    # with the doubled range the trackers reach the ~2A plateau
    assert abs(top / 8 - 2 * A) <= 0.10 * 2 * A, avgs
    # the selected tap's RSA is on the plateau too
    assert avgs[chip.best_lag] / 8 >= 0.85 * 2 * A, avgs


def test_adaptive_knee_tracks_tau():
    taus = [0.0, 0.32, 0.64, 0.96]
    picks = [[adaptive_knee(t, seed).best_lag for seed in (1, 2, 3)] for t in taus]
    medians = [sorted(p)[1] for p in picks]
    assert medians == sorted(medians), picks          # monotone in tau
    assert medians[0] < medians[-1], picks             # and actually moves
    # stable across recordings: seeds agree within one tap
    assert all(max(p) - min(p) <= 1 for p in picks), picks


def test_argmax_would_saturate_without_div2():
    """Why lag_div2 + knee exist: with the 1.24 s line, the tap averages are
    still rising at tap 24, so no selection rule can see the plateau."""
    for tau_s in (0.32, 0.64):
        chip = RsaChip(adaptive=True)
        run(chip, generate(tau_s=tau_s, rsa_amp=A), lag=0, cfg1_extra=0x10)
        avgs = [t.avg for t in chip.trackers]
        assert avgs == sorted(avgs) and avgs[3] > avgs[2], avgs


def test_lag_div2_shifts_every_other_sample():
    for div2, expected in ((0, list(range(1, 11))), (1, [0, 1, 1, 2, 2, 3, 3, 4, 4, 5])):
        chip = RsaChip()
        chip.write(A_CFG1, div2 << 6)
        shifts = []
        real_push = chip.line.push
        chip.line.push = lambda p: (shifts.append(p), real_push(p))
        counts = []
        for k in range(10):
            chip.write(A_RESP, 100 if k % 4 < 2 else -100 & 0xFF)
            counts.append(len(shifts))
        assert counts == expected, (div2, counts)


# ---- bit-level unit checks (these mirror the RTL unit tests) -----------------

def test_iir_matches_formula_and_floors():
    rp = RespPhase()
    rp.step(-128, 0)
    assert rp.s == (-512) >> 2 == -128
    rp.step(-128, 0)
    assert rp.s == -128 + ((-512 + 128) >> 2) == -224
    for _ in range(200):
        rp.step(127, 0)
    assert rp.s <= 508
    for _ in range(200):
        rp.step(-128, 0)
    assert rp.s >= -512


def test_hysteresis_switches_only_past_H():
    rp = RespPhase()
    for _ in range(50):
        rp.step(40, 15)              # rise and settle; stays INSP
    assert rp.phase == INSP
    peak = rp.peak
    while rp.phase == INSP:
        rp.step(0, 15)
    assert rp.s < peak - (15 << 2) and rp.trough == rp.s


def test_lag_line_taps():
    ll = LagLine()
    ll.push(EXP)
    for _ in range(31):
        ll.push(INSP)
    assert ll.tap(31) == EXP and ll.tap(30) == INSP
    ll.push(INSP)
    assert ll.bits == 0


def test_tracker_empty_window_and_extremes():
    t = RsaTracker()
    t.rr(4095, EXP)
    t.resp(EXP)
    t.resp(INSP)                     # breath end, INSP window empty
    assert t.empty == 1 and t.count == 0 and t.tick == 0
    t.rr(0, INSP)
    t.resp(EXP)
    t.rr(4095, EXP)
    t.resp(INSP)
    assert t.rsa == 4095 and t.count == 1 and t.tick == 1
    assert t.avg == (4095 << 3) >> 3


def test_rsa_clamps_to_zero():
    t = RsaTracker()
    t.rr(900, INSP)
    t.resp(EXP)
    t.rr(800, EXP)
    t.resp(INSP)
    assert t.rsa == 0 and t.count == 1


def test_clear_stats_mid_breath_keeps_phase_state():
    chip = RsaChip()
    for addr, data in scenario_writes("nominal")[:700]:
        chip.write(addr, data)
    s, tick, line = chip.resp_phase.s, chip.trackers[0].tick, chip.line.bits
    chip.write(A_CTRL, 1)
    t = chip.trackers[0]
    assert (t.rsa, t.avg, t.count, t.seen_insp, t.seen_exp) == (0, 0, 0, 0, 0)
    assert (chip.resp_phase.s, t.tick, chip.line.bits) == (s, tick, line)


def test_register_map():
    chip = RsaChip()
    chip.write(A_CFG0, 0xFF)
    chip.write(A_CFG1, 0xFF)
    assert chip.lag == 31 and chip.h == 15
    assert chip.read(7) == 0xA5
    assert chip.read(6) & 0x1F == 31
    chip.write(A_RESP, 0x80)         # -128
    assert chip.read(5) == ((-128) & 0x3FF) >> 2
    chip.write(A_RR_LO, 0xFF)
    chip.write(A_RR_HI, 0xFF)        # only low nibble used -> 4095
    assert chip.trackers[0].max_exp in (0, 4095) and chip.trackers[0].min_insp in (4095,)


def test_vector_scenarios_cover_outputs():
    for name in SCENARIOS:
        chip = RsaChip()
        ticks = set()
        empties = 0
        for addr, data in scenario_writes(name):
            before = chip.status
            chip.write(addr, data)
            ticks.add(chip.breath_tick)
            empties += chip.status and not before
        assert ticks == {0, 1}, name
        assert empties >= 1, name
