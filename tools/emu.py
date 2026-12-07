"""Cycle-accurate StreamCore emulator with the same bus interface as RsaChip.

One instruction per cycle, so the cycles an event takes = instructions it
executes (HALT included). `last_cycles` reports the most recent event.
"""

PROG_DEPTH = 128          # emulator holds the full PC range; RTL sizes to the program
OUT_WIDTHS = (12, 15, 8, 10, 2, 16)   # RSA, AVG, COUNT, S, STAT, HIST
O_RSA, O_AVG, O_COUNT, O_S, O_STAT, O_HIST = range(6)
MAX_CYCLES = 1000


def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def sext(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


class StreamCore:
    def __init__(self):
        self.prog = [0] * PROG_DEPTH
        self.reset()

    def reset(self):
        """Hardware reset. Program memory and entries reset too (must reload)."""
        self.regs = [0] * 8
        self.regs[3] = 0x1000     # min_insp sentinel: larger than any RR
        self.regs[4] = 0xFFFF     # max_exp sentinel: -1
        self.lt = self.eq = 0
        self.outs = [0] * 6
        self.rr_lo = self.rr = self.x = self.ctrl = 0
        self.lag = self.h = 0
        self.ptr = 0
        self.byte_hi = 0
        self.lo_byte = 0
        self.rr_entry = self.ctrl_entry = 0
        self.prog = [0] * PROG_DEPTH
        self.last_cycles = 0
        self.cycle_log = {"RESP": [], "RR": [], "CTRL": []}

    # ---- bus ---------------------------------------------------------------
    def write(self, addr, data):
        data &= 0xFF
        if addr == 0:
            self.rr_lo = data
        elif addr == 1:
            self.rr = ((data & 0xF) << 8) | self.rr_lo
            self._run(self.rr_entry, "RR")
        elif addr == 2:
            self.x = data
            self._run(0, "RESP")
        elif addr == 3:
            self.lag = data & 0xF
        elif addr == 4:
            self.h = data & 0xF
        elif addr == 5:
            self.ctrl = data
            self._run(self.ctrl_entry, "CTRL")
        elif addr == 6:
            if not self.byte_hi:
                self.lo_byte = data
            else:
                self.prog[self.ptr % PROG_DEPTH] = (data << 8) | self.lo_byte
                self.ptr = (self.ptr + 1) & 0x7F
            self.byte_hi ^= 1
        elif addr == 7:
            if data & 0x80:
                if data & 1:
                    self.ctrl_entry = self.ptr
                else:
                    self.rr_entry = self.ptr
            else:
                self.ptr = data & 0x7F
                self.byte_hi = 0

    def read(self, addr):
        rsa, avg, count, s, stat, hist = self.outs
        if addr == 0:
            return rsa & 0xFF
        if addr == 1:
            return ((stat >> 1) << 5) | ((stat & 1) << 4) | (rsa >> 8)
        if addr == 2:
            return avg & 0xFF
        if addr == 3:
            return (avg >> 8) & 0x7F
        if addr == 4:
            return count
        if addr == 5:
            return (s >> 2) & 0xFF
        if addr == 6:
            return ((hist & 1) << 7) | (((hist >> self.lag) & 1) << 6) | self.lag
        return 0xA5

    def read_all(self):
        return [self.read(a) for a in range(8)]

    @property
    def breath_tick(self):
        return self.outs[O_STAT] & 1

    @property
    def status(self):
        return (self.outs[O_STAT] >> 1) & 1

    # ---- core --------------------------------------------------------------
    def _in(self, port):
        if port == 0:
            return sext(self.x, 8)
        if port == 1:
            return self.rr
        if port == 2:
            return self.lag
        if port == 3:
            return self.h
        if port == 4:
            return self.ctrl
        if 16 <= port <= 21:
            return self.outs[port - 16]
        return 0

    def _run(self, pc, kind):
        r = self.regs
        cycles = 0
        while True:
            cycles += 1
            if cycles > MAX_CYCLES:
                raise RuntimeError(f"{kind} event did not HALT")
            w = self.prog[pc]
            pc = (pc + 1) & 0x7F
            op = w >> 12
            rd = (w >> 9) & 7
            rs = (w >> 6) & 7
            src = sext(w & 0x1F, 5) if (w >> 5) & 1 else s16(r[w & 7])
            a = s16(r[rs])
            if op == 0:                                   # HALT
                break
            elif op == 1:                                 # LDI
                r[rd] = sext(w & 0x1FF, 9) & 0xFFFF
            elif 2 <= op <= 10:
                if op == 2:
                    v = a + src
                elif op == 3:
                    v = a - src
                elif op == 4:
                    v = a & src
                elif op == 5:
                    v = a | src
                elif op == 6:
                    v = a ^ src
                elif op == 7:
                    v = min(a, src)
                elif op == 8:
                    v = max(a, src)
                elif op == 9:
                    v = a << (src & 15)
                else:
                    v = a >> (src & 15)                   # arithmetic on signed a
                r[rd] = v & 0xFFFF
            elif op == 11:                                # CMP
                self.lt, self.eq = int(a < src), int(a == src)
            elif op == 12:                                # SKIP
                cond = w & 7
                take = {0: self.lt, 1: not self.lt, 2: self.eq, 3: not self.eq,
                        4: not self.lt and not self.eq, 5: self.lt or self.eq}.get(cond, 0)
                if take:
                    pc = (pc + 1) & 0x7F
            elif op == 13:                                # JMP
                pc = w & 0x7F
            elif op == 14:                                # IN
                r[rd] = self._in(w & 0x1F) & 0xFFFF
            elif op == 15:                                # OUT
                port = w & 0x1F
                if port < 6:
                    self.outs[port] = r[rs] & ((1 << OUT_WIDTHS[port]) - 1)
        self.last_cycles = cycles
        self.cycle_log[kind].append(cycles)
