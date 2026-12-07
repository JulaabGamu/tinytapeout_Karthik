# RSA Vagal-Tone Engine (Tiny Tapeout, GF180)

Streaming digital ASIC that computes peak-valley respiratory sinus arrhythmia (RSA)
from R-R intervals and respiration samples, with phase-lag compensation.
The summary below is binding; it closes the gaps in the original plan PDF.

## Source of truth
- model/rsa_model.py is the golden model. RTL must match it bit for bit.
- If RTL and model disagree, check both against this file before changing either.
- Never loosen a test to make it pass.

## RTL rules
- Verilog-2005 only. No SystemVerilog, no initial blocks, no latches, no delays.
- One clock (clk), synchronous active-low reset (rst_n). Every register resets.
- No combinational loops. No gated or derived clocks; use clock enables.
- Top: tt_um_julaabgamu_rsa in src/project.v, standard TT ports. `RSA_ADAPTIVE` define (default 0) selects the build; tests/lint pass -DRSA_ADAPTIVE=1.
- uio_oe = 8'b0110_0000 constant. Drive every output bit. Mark unused inputs in `_unused`.
- Keep src/ free of simulation-only code.
- Lint: verilator --lint-only -Wall -Wno-DECLFILENAME --top-module tt_um_julaabgamu_rsa [-DRSA_ADAPTIVE=1] src/*.v

## Interface
Write: set ui_in (data) and uio[3:1] (addr), raise uio[0], hold >=3 clocks, lower, hold >=3 clocks.
Strobe is 2-flop synchronized; acts on the rising edge. Results are valid 6 clocks after the rise.
- 0 RR_LO RR[7:0] (latched) · 1 RR_HI RR[11:8] in [3:0], commits a beat · 2 RESP signed 8-bit, commits a sample
- 3 CFG0 L[4:0] · 4 CFG1 H[3:0], adaptive_en[4], use_best_lag[5], lag_div2[6] · 5 CTRL clear_stats[0], clear_status[1] (pulses)
Read: uo_out = register at addr (combinational on uio[3:1]).
- 0 RSA[7:0] · 1 {best_lag[1:0], empty, tick, RSA[11:8]} · 2 AVG[7:0] · 3 {0, AVG[14:8]}
- 4 breath_count · 5 s[9:2] · 6 {phase, delayed_phase, 0, L_used[4:0]} · 7 0xA5
uio_out[5] = breath_tick (toggles per result), uio_out[6] = sticky empty-window status.

## Algorithm (integer only). Encoding INSP=0, EXP=1.
Per RESP write, in this order:
1. s += ((x<<2) - s) >>> 2  (s 10-bit signed Q8.2; arithmetic shift = floor).
2. INSP: if s < peak-(H<<2) -> EXP, trough=s; else peak=max(peak,s).
   EXP:  if s > trough+(H<<2) -> INSP, peak=s; else trough=min(trough,s). Compare in 11-bit signed.
3. Shift the new phase into a 32-bit line (with lag_div2: only on every 2nd sample, a 1-bit counter that
   toggles each RESP and shifts when it was 1); line[0] = last shifted phase; delayed = line[L].
4. Per tracker: if prev_delayed==EXP and delayed==INSP (end of breath):
   both windows saw a beat -> RSA = max(0, max_exp-min_insp); AVG += ((RSA<<3)-AVG) >>> 3 (16-bit signed diff,
   AVG 15-bit Q12.3); tick ^= 1; count++ (8-bit wrap). Otherwise set sticky empty. Then min_insp=4095,
   max_exp=0, seen flags cleared. Always prev_delayed = delayed.
Per RR_HI write: beat RR goes to the tracker's current delayed phase (INSP: min_insp=min, EXP: max_exp=max).
Reset: div_cnt=0, lag_div2=0, s=0, phase=INSP, peak=trough=0, line=0, prev_delayed=INSP, windows cleared, RSA=AVG=count=tick=empty=0.
clear_stats: windows, RSA, AVG, count, best_lag cleared; s/phase/line/tick/prev untouched. clear_status: empty=0.
ADAPTIVE=1: 4 trackers at taps 0/8/16/24. If adaptive_en, after each RESP best_lag = knee: lowest index with
AVG >= top - (top>>3), top = max AVG. (Argmax is useless: RSA plateaus once L passes tau.) sel = use_best_lag ? best_lag : L[4:3]; all per-breath outputs come from tracker[sel]; L_used = sel*8.
ADAPTIVE=0: one tracker at tap L; best_lag reads 0; L_used = L.

## Commands
- Model tests: .venv/bin/python -m pytest model/
- Vectors: .venv/bin/python model/make_vectors.py
- RTL tests (run FROM test/, the template Makefile uses $(PWD)): cd test && make -B [RSA_ADAPTIVE=1]
- Unit tests: cd test && make -B -f Makefile.units UNIT=<resp_phase|lag_line|rsa_tracker|lag_select> sim  (or `all`)
- Area check: yosys -p "read_verilog -DRSA_ADAPTIVE=0 src/*.v; synth -top tt_um_julaabgamu_rsa -flatten; check -assert; stat"

## Workflow
- Run model tests, RTL tests and lint after every RTL change, for both ADAPTIVE values.
- Do not edit .github/workflows/ or the template's tb.v ports (only the module name in tb.v).
- Keep info.yaml source_files and test/Makefile PROJECT_SOURCES in sync with src/.
- Small commits; explain any area or timing tradeoff in the message.
