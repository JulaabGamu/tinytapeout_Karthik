; RSA workload for StreamCore. Must match model/rsa_model.py (ADAPTIVE=0, L 0..15)
; on every read register after every bus write.
;
; Registers (persistent between events)
;   r0  s          smoothed respiration, Q8.2
;   r1  ext        peak while INSP, trough while EXP
;   r2  hist       phase history, bit0 = newest phase (INSP=0, EXP=1)
;   r3  min_insp   0x1000 = empty window (bigger than any RR)
;   r4  max_exp    -1     = empty window
;   r5  avg        Q12.3
;   r6, r7         scratch
; COUNT, STAT {empty, tick}, RSA live in output registers and are read back with IN.

; ---------------- RESP event (PC 0) ----------------
        IN   r7, X
        SHL  r7, r7, 2
        SUB  r7, r7, r0
        SHR  r7, r7, 2          ; ((x<<2) - s) >>> 2
        ADD  r0, r0, r7         ; s += ...
        OUT  S, r0
        IN   r7, H
        SHL  r7, r7, 2          ; r7 = H << 2
        AND  r6, r2, 1          ; r6 = current phase
        CMP  r6, 0
        SKIP eq
        JMP  in_exp
; INSP: flip to EXP when s < peak - hq, else track the peak
        SUB  r7, r1, r7
        MAX  r1, r1, r0
        CMP  r0, r7
        SKIP lt
        JMP  push
flip:   ADD  r1, r0, 0          ; new extreme = s
        XOR  r6, r6, 1          ; toggle phase
push:   IN   r7, L              ; prev delayed = hist[L] before the shift
        SHR  r7, r2, r7
        AND  r7, r7, 1
        SHL  r2, r2, 1
        OR   r2, r2, r6
        OUT  HIST, r2
        IN   r6, L              ; delayed = hist[L] after the shift
        SHR  r6, r2, r6
        AND  r6, r6, 1
        CMP  r6, r7             ; breath end <=> delayed(0) < prev(1)
        SKIP lt
        HALT
; ---- end of breath ----
        LDI  r7, 1
        SHL  r7, r7, 12         ; r7 = 0x1000 (empty sentinel)
        CMP  r3, r7
        SKIP lt
        JMP  empty
        CMP  r4, 0
        SKIP ge
        JMP  empty
        SUB  r6, r4, r3
        MAX  r6, r6, 0          ; RSA = max(0, max_exp - min_insp)
        OUT  RSA, r6
        SHL  r6, r6, 3
        SUB  r6, r6, r5
        SHR  r6, r6, 3
        ADD  r5, r5, r6         ; AVG += ((RSA<<3) - AVG) >>> 3
        OUT  AVG, r5
        IN   r6, O_COUNT
        ADD  r6, r6, 1
        OUT  COUNT, r6          ; 8-bit register wraps
        IN   r6, O_STAT
        XOR  r6, r6, 1          ; tick ^= 1
        OUT  STAT, r6
        JMP  reset_win
empty:  IN   r6, O_STAT
        OR   r6, r6, 2          ; sticky empty flag
        OUT  STAT, r6
reset_win:
        ADD  r3, r7, 0          ; min_insp = 0x1000
        LDI  r4, -1             ; max_exp = -1
        HALT

; EXP: flip to INSP when s > trough + hq, else track the trough
in_exp: ADD  r7, r1, r7
        MIN  r1, r1, r0
        CMP  r7, r0
        SKIP lt
        JMP  push
        JMP  flip

; ---------------- RR event ----------------
rr:     IN   r7, RR
        IN   r6, L
        SHR  r6, r2, r6
        AND  r6, r6, 1          ; current delayed phase
        CMP  r6, 0
        SKIP eq
        JMP  rr_exp
        MIN  r3, r3, r7
        HALT
rr_exp: MAX  r4, r4, r7
        HALT

; ---------------- CTRL event ----------------
ctrl:   IN   r7, CTRL
        AND  r6, r7, 1
        CMP  r6, 0
        SKIP ne
        JMP  ctrl_status
        LDI  r6, 0              ; clear_stats: RSA, AVG, COUNT, windows
        OUT  RSA, r6
        OUT  COUNT, r6
        ADD  r5, r6, 0
        OUT  AVG, r6
        LDI  r3, 1
        SHL  r3, r3, 12
        LDI  r4, -1
ctrl_status:
        AND  r6, r7, 2
        CMP  r6, 0
        SKIP ne
        HALT
        IN   r6, O_STAT         ; clear_status: keep tick, drop empty
        AND  r6, r6, 1
        OUT  STAT, r6
        HALT
