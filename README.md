![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# RSA Vagal-Tone Engine (Tiny Tapeout, GF180)

A streaming digital ASIC that computes **respiratory sinus arrhythmia (RSA)**, a standard index of
cardiac vagal tone, from heartbeat (R-R) intervals and a respiration signal, with compensation for the
lag between breathing and heart rate. All of it is integer logic in a single 1x1 Tiny Tapeout tile.

The project asks one question: **for this workload, what does a dedicated datapath buy over a small
programmable core running the same algorithm?** Both were built, verified bit for bit against
the same golden model, and hardened through the same GF180 flow.

> **Finding.** The dedicated engine does the same job in **1/11 of the cell area** (1,265 vs 13,383
> standard cells, 1 tile vs 8), at **1/19 of the flow's power estimate**, and spends **2 clocks per sample
> instead of 29 on average (54 worst case)**. It also meets the 10 MHz target at the slow corner
> (125 °C, slow silicon) with 33 ns of margin. The programmable core misses that corner.

- Datasheet (pinout, register map, how to test): [docs/info.md](docs/info.md)
- Programmable-core ISA and port map: [docs/streamcore_spec.md](docs/streamcore_spec.md)
- Submitted design: tag [`tile-v1`](../../tree/tile-v1) (single tracker, 1x1, 10 MHz)

## How it works

Every respiration sample (25 Hz) is smoothed by a one-pole IIR filter. A hysteresis detector then classifies it as
inspiration or expiration. The phase bit goes into a 32-deep shift register, and a tap `L` along it gives the
*delayed* phase, which compensates for the heart answering the breath late. Each heartbeat is assigned to the
delayed phase: the shortest R-R during inspiration and the longest during expiration are kept. At the end of each breath
the engine outputs `RSA = max(0, max_exp - min_insp)` and updates a running average. The full spec is in
[CLAUDE.md](CLAUDE.md), and the bit-exact reference is [model/rsa_model.py](model/rsa_model.py).

![signals](docs/fig_signals.png)

## What the lag does (and why the plan's assumption was wrong)

The original plan expected RSA to **peak** when the lag tap `L` matches the physiological lag τ.
It doesn't. With peak-valley RSA, the shortest beat lands in the delayed inspiration window only once
`L` has passed τ, and it stays there for roughly half a breath. So RSA as a function of `L` **steps up and then
plateaus** at about 2A (A = the RSA amplitude in the signal):

| τ (true lag) | plateau (2A = 120 ms) | knee: first L at 90% of plateau |
|---|---|---|
| 0.00 s | 117 ms | 0.60 s |
| 0.32 s | 116 ms | 0.80 s |
| 0.64 s | 108 ms | 1.00 s |

![rsa vs lag](docs/fig_rsa_vs_lag.png)

Two consequences:

1. **Amplitude recovery works.** Any `L` on the plateau measures about 2A, within 10%.
2. **Lag recovery needs the knee, not the peak.** Picking the tap with the highest RSA is useless, because it just picks
   the longest lag. The knee moves steadily with τ, at about 0.6 s per second of τ, because the filter delay,
   hysteresis and beat spacing add a margin that shrinks as τ grows. With the 1.24 s line the tap averages
   were still rising at the last tap, so `lag_div2` (shift every second sample, 2.48 s range) was added. The adaptive build
   reports the knee: the lowest of 4 taps whose average is within 1/8 of the best. Over 3 recordings per τ, it picks
   taps 1, 2, 2, 3 for τ = 0, 0.32, 0.64, 0.96 s, always the same tap across recordings, and the tap it picks is on the plateau.

![knee](docs/fig_knee.png)

In adaptive mode with `use_best_lag` set, the outputs follow the selected tracker. When the selection changes, RSA and
the breath count can jump, because they come from a different tracker.

## Dedicated vs programmable: PPA

All designs were hardened by the Tiny Tapeout GF180 GitHub Action (LibreLane, gf180mcuD) at a 100 ns (10 MHz) clock constraint.
All have 0 DRC, 0 LVS and 0 hold violations, and all pass precheck and the gate-level test.

| design | tiles | std cells | flops | cell area µm² | util % | fmax slow / typ (MHz) | power mW* | cycles per sample / beat |
|---|---|---|---|---|---|---|---|---|
| **Dedicated, 1 tracker (tile-v1)** | 1x1 | 1,265 | 140 | 33,448 | 68.0 | 14.8 / 20.3 | 0.76 | 2 / 1 |
| Dedicated, 4 trackers + knee | 2x2 | 3,611 | 327 | 95,056 | 45.7 | 13.3 / 20.8 | 1.70 | 3 / 1 |
| StreamCore + `programs/rsa.s` | 4x2 | 13,383 | 1,942 | 385,587 | 87.8 | **7.8** / 15.4 | 14.38 | 28.8 mean, 54 max / 9 |

\* The flow's estimate at 10 MHz with default switching activity, useful only for comparing designs. It is not a
wearable power figure.

How to read the table:

- **fmax is the speed of the netlist the tools built for 10 MHz**, not the RTL's limit. With a loose constraint the tools stop
  optimising once timing is met. The same single-tracker RTL hardened at 50 MHz reached 30.7 MHz at the slow corner. Every row
  uses the same constraint, so the comparison is fair. StreamCore has 389 setup violations across the three slow-corner
  RC extractions (worst −28 ns) and none at the typical or fast corners.
- **Cycles** count the compute after the bus synchroniser: the dedicated datapath updates the phase and lag line on the
  first clock and the tracker on the second (adaptive: a third for the knee). A beat takes one clock. StreamCore's numbers are measured on the RTL and match the emulator cycle for cycle.
- **The adaptive build doesn't fit 1x2.** Its cells would fill about 91% of the 1x2 core, and that hardening run was still
  routing after 4 hours. At 2x2 it closes in minutes. That is why `tile-v1` is the single-tracker build.
- **Fairness notes.**
  - StreamCore supports lags 0–15 (the dedicated engine supports 0–31) and runs one tracker, so it is
    comparable to the 1-tracker row, and slightly favoured.
  - 1,664 of StreamCore's 1,942 flops are its 104×16 program memory. On a real chip that would be a ROM or SRAM macro,
    which Tiny Tapeout's digital flow doesn't offer. Even without it, StreamCore keeps 278 flops, about twice the tile's 140, plus a full ALU, decoder and register file.
  - The program is 98 instructions. The plan's 32-word budget was not realistic for two event handlers.

## Repository map

| path | what |
|---|---|
| `src/` | dedicated engine RTL (Verilog-2005): bus, phase detector, lag line, tracker, knee selector |
| `model/` | golden model, synthetic generator, test vectors, model tests, plots |
| `test/` | cocotb tests: full-chip vectors at the pins (RTL and gate level) + per-module unit tests |
| `tools/` | StreamCore assembler, emulator and its tests; `ppa.py` builds the table above from Actions runs |
| `programs/rsa.s` | the RSA program for StreamCore |
| `streamcore/` | StreamCore RTL and its cocotb test (hardened from branch `streamcore-harden`) |

## Reproduce

```sh
python -m venv .venv && .venv/bin/pip install -r test/requirements.txt numpy matplotlib pytest
.venv/bin/python -m pytest model/ tools/          # golden model + StreamCore emulator
cd test && make -B && make -B RSA_ADAPTIVE=1     # RTL vs model at the pins
python tools/ppa.py <gds_run_id>=label ...         # PPA row from a GDS Actions run
```

Built for [Tiny Tapeout](https://tinytapeout.com). See the [FAQ](https://tinytapeout.com/faq/) for how the chip is made.
