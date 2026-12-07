"""Bit-exact golden model of the RSA Vagal-Tone Engine.

This file is the single source of truth. The RTL in src/ must reproduce every
register read this model produces, bit for bit. Pure standard-library Python so
the cocotb tests can import it in CI (which only installs test/requirements.txt).

Model structure mirrors the RTL modules one to one:
    RespPhase   <-> src/resp_phase.v   (IIR smoothing + hysteresis phase detector)
    LagLine     <-> src/lag_line.v     (32-deep phase shift register + taps)
    RsaTracker  <-> src/rsa_tracker.v  (min/max windows, per-breath RSA, average)
    RsaChip     <-> src/project.v      (register file, read mux, adaptive select)

Encodings: phase INSP = 0, EXP = 1.
"""

INSP = 0
EXP = 1

# Register addresses (write side)
A_RR_LO, A_RR_HI, A_RESP, A_CFG0, A_CFG1, A_CTRL = 0, 1, 2, 3, 4, 5

ADAPTIVE_TAPS = (0, 8, 16, 24)
CHIP_ID = 0xA5


def to_signed(value, bits):
    """Interpret the low `bits` of value as two's complement."""
    value &= (1 << bits) - 1
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class RespPhase:
    """Respiration smoothing (one-pole IIR, Q8.2) and hysteresis phase detector."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.s = 0          # 10-bit signed, Q8.2
        self.phase = INSP
        self.peak = 0       # 10-bit signed, Q8.2
        self.trough = 0     # 10-bit signed, Q8.2

    def step(self, x, h):
        """One respiration sample. x: signed 8-bit, h: 4-bit hysteresis (raw units)."""
        # 1. IIR: s += ((x << 2) - s) >>> 2. Python >> on negatives floors,
        #    which is exactly what Verilog's arithmetic shift >>> does.
        self.s = self.s + (((x << 2) - self.s) >> 2)
        assert -512 <= self.s <= 511
        hq = h << 2  # hysteresis in Q8.2
        # 2. Hysteresis. Comparisons are 11-bit signed in RTL, so no wrap here.
        if self.phase == INSP:
            if self.s < self.peak - hq:
                self.phase = EXP
                self.trough = self.s
            elif self.s > self.peak:
                self.peak = self.s
        else:
            if self.s > self.trough + hq:
                self.phase = INSP
                self.peak = self.s
            elif self.s < self.trough:
                self.trough = self.s
        return self.phase


class LagLine:
    """32-deep shift register of phase bits. Tap 0 = the phase just computed."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.bits = 0

    def push(self, phase):
        self.bits = ((self.bits << 1) | phase) & 0xFFFFFFFF

    def tap(self, lag):
        return (self.bits >> lag) & 1


class RsaTracker:
    """Per-breath peak-valley RSA on one delayed-phase stream."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.prev_delayed = INSP
        self.tick = 0
        self.empty = 0
        self.clear_stats()

    def clear_stats(self):
        self._clear_windows()
        self.rsa = 0        # 12-bit
        self.avg = 0        # 15-bit, Q12.3
        self.count = 0      # 8-bit, wraps

    def _clear_windows(self):
        self.min_insp = 4095
        self.max_exp = 0
        self.seen_insp = 0
        self.seen_exp = 0

    def rr(self, rr, delayed):
        """A beat arrives; assign it to the current delayed phase."""
        if delayed == INSP:
            self.min_insp = min(self.min_insp, rr)
            self.seen_insp = 1
        else:
            self.max_exp = max(self.max_exp, rr)
            self.seen_exp = 1

    def resp(self, delayed):
        """After a respiration sample: close the breath on delayed EXP -> INSP."""
        if self.prev_delayed == EXP and delayed == INSP:
            if self.seen_insp and self.seen_exp:
                self.rsa = max(0, self.max_exp - self.min_insp)
                # AVG += ((RSA << 3) - AVG) >>> 3, both sides Q12.3, 16-bit signed diff
                self.avg = self.avg + (((self.rsa << 3) - self.avg) >> 3)
                assert 0 <= self.avg < (1 << 15)
                self.tick ^= 1
                self.count = (self.count + 1) & 0xFF
            else:
                self.empty = 1
            self._clear_windows()
        self.prev_delayed = delayed


class RsaChip:
    """Register-level model of the whole tile, driven by host bus writes."""

    def __init__(self, adaptive=False):
        self.adaptive = adaptive
        self.reset()

    def reset(self):
        self.rr_lo = 0
        self.lag = 0              # CFG0 L[4:0]
        self.h = 0                # CFG1[3:0]
        self.adaptive_en = 0      # CFG1[4]
        self.use_best_lag = 0     # CFG1[5]
        self.lag_div2 = 0         # CFG1[6]: lag line shifts every 2nd sample
        self.div_cnt = 0          # 1-bit sample counter for lag_div2
        self.best_lag = 0         # 2-bit tap index, ADAPTIVE only
        self.resp_phase = RespPhase()
        self.line = LagLine()
        n = len(ADAPTIVE_TAPS) if self.adaptive else 1
        self.trackers = [RsaTracker() for _ in range(n)]

    # ---- derived selection -------------------------------------------------
    def sel(self):
        """Index of the tracker that drives the outputs."""
        if not self.adaptive:
            return 0
        return self.best_lag if self.use_best_lag else (self.lag >> 3)

    def tap_of(self, i):
        return ADAPTIVE_TAPS[i] if self.adaptive else self.lag

    def lag_used(self):
        return self.tap_of(self.sel())

    # ---- events ------------------------------------------------------------
    def write(self, addr, data):
        data &= 0xFF
        if addr == A_RR_LO:
            self.rr_lo = data
        elif addr == A_RR_HI:
            rr = ((data & 0xF) << 8) | self.rr_lo
            for i, t in enumerate(self.trackers):
                t.rr(rr, self.line.tap(self.tap_of(i)))
        elif addr == A_RESP:
            phase = self.resp_phase.step(to_signed(data, 8), self.h)
            # lag_div2: shift on every 2nd sample only, doubling the lag range
            # (0..2.48 s at 25 Hz) at 80 ms resolution. Trackers still run every
            # sample; the delayed phase simply holds between shifts.
            if not self.lag_div2 or self.div_cnt:
                self.line.push(phase)
            self.div_cnt ^= 1
            for i, t in enumerate(self.trackers):
                t.resp(self.line.tap(self.tap_of(i)))
            if self.adaptive and self.adaptive_en:
                self.best_lag = self._knee()
        elif addr == A_CFG0:
            self.lag = data & 0x1F
        elif addr == A_CFG1:
            self.h = data & 0xF
            self.adaptive_en = (data >> 4) & 1
            self.use_best_lag = (data >> 5) & 1
            self.lag_div2 = (data >> 6) & 1
        elif addr == A_CTRL:
            if data & 1:
                for t in self.trackers:
                    t.clear_stats()
                self.best_lag = 0
            if data & 2:
                for t in self.trackers:
                    t.empty = 0
        # addr 6, 7: no write effect

    def _knee(self):
        """Lowest tap whose average is within 1/8 of the best one.

        Peak-valley RSA rises with lag until the delayed windows capture the
        extremes, then plateaus at ~2A. Argmax lands anywhere on that plateau;
        the knee (first tap on it) is what moves with the physiological lag.
        """
        avgs = [t.avg for t in self.trackers]
        top = max(avgs)
        threshold = top - (top >> 3)
        return next(i for i, a in enumerate(avgs) if a >= threshold)

    # ---- outputs -----------------------------------------------------------
    def read(self, addr):
        t = self.trackers[self.sel()]
        if addr == 0:
            return t.rsa & 0xFF
        if addr == 1:
            return (self.best_lag << 6) | (t.empty << 5) | (t.tick << 4) | (t.rsa >> 8)
        if addr == 2:
            return t.avg & 0xFF
        if addr == 3:
            return (t.avg >> 8) & 0x7F
        if addr == 4:
            return t.count
        if addr == 5:
            return (self.resp_phase.s >> 2) & 0xFF
        if addr == 6:
            delayed = self.line.tap(self.lag_used())
            return (self.resp_phase.phase << 7) | (delayed << 6) | self.lag_used()
        return CHIP_ID

    def read_all(self):
        return [self.read(a) for a in range(8)]

    @property
    def breath_tick(self):   # uio_out[5]
        return self.trackers[self.sel()].tick

    @property
    def status(self):        # uio_out[6]
        return self.trackers[self.sel()].empty
