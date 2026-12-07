# StreamCore specification

StreamCore is a small event-driven programmable core. It runs the same RSA workload as the dedicated engine, which makes it possible to measure what programmability costs in silicon, comparing like for like.

**Fairness rules:**
- Same bus protocol.
- Same read registers, bit for bit.
- Same golden model (`model/rsa_model.py`, ADAPTIVE=0).
- Same clock target and the same flow.
- Lag limited to 0–15 on both designs.

## Machine

| Item | Spec |
|---|---|
| Datapath | 16-bit, one shared ALU, one instruction per cycle, no pipeline |
| Registers | r0–r7, 16-bit, persistent between events. Reset values: r3 = 0x1000, r4 = 0xFFFF, all others 0 |
| Flags | `lt`, `eq`, set by CMP (signed compare) |
| Program memory | `PROG_DEPTH` × 16-bit words in flip-flops, loaded over the bus. The PC is 7 bits. |
| Events | RESP write: start at PC 0. RR_HI write: start at `rr_entry`. CTRL write: start at `ctrl_entry`. Each runs until HALT. |
| Busy | `uio_out[7]` is high while a program runs. The host must not write again until it drops. |
| Output registers | RSA (12 bits), AVG (15), COUNT (8), S (10), STAT (2: tick, empty), HIST (16). Each is written by OUT and can be read back by IN. |

Phase history is a 16-bit register shifted once per sample, so the lag range is 0–15. The read mux derives `phase = HIST[0]` and `delayed = HIST[L]` itself.

## Instruction encoding (16 bits)

| op [15:12] | mnemonic | fields | effect |
|---|---|---|---|
| 0 | HALT | – | end of event |
| 1 | LDI rd, imm9 | rd [11:9], imm9 [8:0] signed | rd = imm9 |
| 2–10 | ADD SUB AND OR XOR MIN MAX SHL SHR rd, rs, src | rd [11:9], rs [8:6], i [5], imm5 [4:0] signed / rt [2:0] | rd = rs op src |
| 11 | CMP rs, src | rs [8:6], i [5], imm5/rt | lt = rs < src, eq = rs == src (signed) |
| 12 | SKIP cond | cond [2:0]: 0 lt, 1 ge, 2 eq, 3 ne, 4 gt, 5 le | skip the next instruction if cond holds |
| 13 | JMP target | target [6:0] | pc = target |
| 14 | IN rd, port | rd [11:9], port [4:0] | rd = input port |
| 15 | OUT port, rs | rs [8:6], port [4:0] | output register = rs, truncated to its width |

- `src` is `sext(imm5)` when `i=1`, otherwise `r[rt]`.
- MIN, MAX and CMP are signed.
- SHL is logical and SHR is arithmetic. Both shift by `src[3:0]`.
- All arithmetic wraps at 16 bits.
- MOV is written as `ADD rd, rs, 0`.
- XOR and JMP are not in the original plan's instruction list. They were added because toggling `tick` and branching over multi-instruction blocks need them.

**IN ports:** 0 X (sign-extended 8-bit), 1 RR (12-bit), 2 L (4-bit), 3 H (4-bit), 4 CTRL byte, 16–21 read back output registers RSA, AVG, COUNT, S, STAT, HIST.

**OUT ports:** 0 RSA, 1 AVG, 2 COUNT, 3 S, 4 STAT, 5 HIST.

## Bus (same pins as the dedicated engine)

Addresses 0–5 work exactly as on the dedicated engine. CFG0 keeps L[3:0]. CFG1 keeps H[3:0]; its adaptive and lag_div2 bits are ignored.

Two extra write addresses load the program:

- **6 PROG_DATA:** write the low byte, then the high byte. The second write stores the word at `ptr` and increments `ptr`.
- **7 PROG_CTRL:**
  - `0b0ppppppp` sets `ptr = p` and resets the byte order.
  - `0x80` sets `rr_entry = ptr`.
  - `0x81` sets `ctrl_entry = ptr`.

The read map is identical to the dedicated engine, including 0xA5 at address 7.

## Why the program memory is not 32 words

The plan budgeted 32 instructions. The RSA workload as written in `programs/rsa.s` needs far more, even with 3-operand instructions:
- the IIR filter
- hysteresis with two branches
- the history shift, plus two variable-shift tap extractions
- breath-end detection
- both window-empty checks
- the RSA and AVG updates
- count and tick read-modify-write
- window reset
- the RR handler
- the CTRL handler

`PROG_DEPTH` is set to the assembled length rounded up to a multiple of 8. That gap between the planned 32 words and what the workload needs is itself part of the finding.
