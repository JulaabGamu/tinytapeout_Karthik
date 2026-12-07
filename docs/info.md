<!---
This file is used to generate your project datasheet.
-->

## How it works

The RSA Vagal-Tone Engine computes **respiratory sinus arrhythmia (RSA)**, a standard index of cardiac vagal tone, from a stream of heartbeat intervals (R-R, in ms) and respiration samples. It does this entirely in integer arithmetic. A Python golden model (`model/rsa_model.py`) defines the behaviour bit for bit.

Per respiration sample (written to address 2):

1. **Smoothing.** A one-pole IIR filter: `s += ((x << 2) - s) >>> 2`, where `s` is 10-bit signed Q8.2.
2. **Phase detection with hysteresis.** During inspiration the engine tracks the peak, and switches to expiration once `s` falls more than `H<<2` below it. During expiration it tracks the trough, and switches back once `s` rises more than `H<<2` above it.
3. **Lag compensation.** The phase bit enters a 32-deep shift register. The delayed phase is the bit at tap `L`, which compensates for heart rate lagging behind breathing. By default the register shifts on every sample (0–1.24 s range at 25 Hz). With `lag_div2` set, it shifts on every second sample (0–2.48 s range).
4. **Per-breath RSA.** Each beat is assigned to the delayed phase: `min_insp` holds the shortest R-R during inspiration and `max_exp` the longest during expiration. When the delayed phase goes from expiration back to inspiration, the breath is complete, and the engine outputs `RSA = max(0, max_exp - min_insp)` and updates an exponential running average (Q12.3). A breath where either window saw no beat produces no result and sets a sticky status flag instead.

When built with `RSA_ADAPTIVE=1`, four trackers run in parallel at taps 0, 8, 16 and 24. Peak-valley RSA rises with lag and then levels off at a plateau. The engine reports the *knee* as `best_lag`: the lowest tap whose average is within 1/8 of the best one. The knee is what moves with the physiological lag. The outputs follow either `best_lag` or the manual lag.

### Register map

Writes: put the data on `ui_in` and the address on `uio[3:1]`. Raise `uio[0]` (WR_STROBE) for at least 3 clocks, then lower it for at least 3 clocks.

| addr | write | read |
|---|---|---|
| 0 | RR[7:0] (latched) | RSA[7:0] of the last breath |
| 1 | RR[11:8] in [3:0], commits a beat | {best_lag[1:0], empty, tick, RSA[11:8]} |
| 2 | respiration sample (signed 8-bit) | RSA average [7:0] (Q12.3) |
| 3 | CFG0: L[4:0] | {0, RSA average [14:8]} |
| 4 | CFG1: H[3:0], adaptive_en[4], use_best_lag[5], lag_div2[6] | breath count |
| 5 | CTRL: clear_stats[0], clear_status[1] | smoothed respiration s[9:2] |
| 6 | – | {phase, delayed phase, 0, lag in use[4:0]} |
| 7 | – | 0xA5 (ID) |

`uio[5]` (BREATH_TICK) toggles on every new per-breath result. `uio[6]` (STATUS) is the sticky empty-window flag. Results change only on a respiration write, so a host that reads after BREATH_TICK toggles never sees a torn two-byte value.

## How to test

1. Reset the chip, then read address 7. It should return `0xA5`.
2. Write CFG1 = 4 (hysteresis) and CFG0 = 20 (lag).
3. Stream a recording in time order. For each beat, write its R-R interval to addresses 0 then 1. For each respiration sample, write it to address 2 (default rate 25 Hz).
4. Each time BREATH_TICK toggles, read addresses 0–4.

`model/vectors/*.csv` lists every write together with the expected value of every register after it. `test/test.py` replays these files at the pins and checks everything.

## External hardware

None. Any host that can drive 12 pins works: the RP2040 on the Tiny Tapeout demo board, or a UART bridge on an FPGA.
