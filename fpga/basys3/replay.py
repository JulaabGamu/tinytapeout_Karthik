"""Replay the golden-model vectors through the Basys 3 and check every register.

    pip install pyserial
    python replay.py COM5                 # Windows (Device Manager -> Ports)
    python replay.py /dev/cu.usbserial-X  # macOS
    python replay.py COM5 --only nominal  # one scenario

Each CSV row in model/vectors/ is one bus write plus the expected value of all
8 read registers, breath_tick and status after it (RSA_ADAPTIVE=0 build, the
tile). For every scenario the board resets the tile, checks the ID, then does
every write and compares the 9-byte dump the bridge sends back.
"""

import argparse
import csv
import glob
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VECTORS = os.path.normpath(os.path.join(HERE, "..", "..", "model", "vectors"))
REGS = ["r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7"]
NAMES = ["RSA_LO", "RSA_HI/flags", "AVG_LO", "AVG_HI", "COUNT", "S", "PHASE/LAG", "ID"]


class Board:
    """The bridge protocol. `io` needs write(bytes) and read(n) -> bytes."""

    def __init__(self, io):
        self.io = io

    def _dump(self):
        d = self.io.read(9)
        if len(d) != 9:
            raise TimeoutError(f"board sent {len(d)}/9 bytes: is sw15 down (UART mode) and the bitstream loaded?")
        return list(d[:8]), d[8] & 1, (d[8] >> 1) & 1

    def reset(self):
        self.io.write(b"Z")
        return self._dump()

    def read(self):
        self.io.write(b"R")
        return self._dump()

    def write(self, addr, data):
        self.io.write(bytes([ord("W"), addr, data]))
        return self._dump()


def load(path):
    with open(path) as f:
        return [{k: int(v) for k, v in row.items()} for row in csv.DictReader(f)]


def check(row, regs, tick, status):
    errs = []
    for i, k in enumerate(REGS):
        if regs[i] != row[k]:
            errs.append(f"{NAMES[i]}: got {regs[i]:#04x} want {row[k]:#04x}")
    if tick != row["tick"]:
        errs.append(f"breath_tick: got {tick} want {row['tick']}")
    if status != row["status"]:
        errs.append(f"status: got {status} want {row['status']}")
    return errs


def run_scenario(board, name, rows, max_show=5):
    regs, tick, status = board.reset()
    errors = 0
    if regs[7] != 0xA5 or any(regs[:5]) or tick or status:
        print(f"  [{name}] after reset: regs={[hex(r) for r in regs]} tick={tick} status={status}")
        errors += 1
    t0 = time.time()
    for n, row in enumerate(rows):
        regs, tick, status = board.write(row["addr"], row["data"])
        errs = check(row, regs, tick, status)
        if errs:
            errors += 1
            if errors <= max_show:
                print(f"  [{name}] write #{n} (addr {row['addr']}, data {row['data']}): " + "; ".join(errs))
    dt = time.time() - t0
    print(f"{name:16s} {len(rows):5d} writes  {errors:4d} mismatches  ({dt:.1f} s)")
    return errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("--only", help="run one scenario, e.g. nominal")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    import serial  # pyserial
    io = serial.Serial(args.port, args.baud, timeout=1.0)
    io.reset_input_buffer()
    board = Board(io)

    files = sorted(glob.glob(os.path.join(VECTORS, "*.csv")))
    if args.only:
        files = [f for f in files if os.path.basename(f) == args.only + ".csv"]
    if not files:
        sys.exit(f"no vectors found in {VECTORS}")

    total = sum(run_scenario(board, os.path.basename(f)[:-4], load(f)) for f in files)
    print("PASS: board matches the golden model" if total == 0 else f"FAIL: {total} mismatching writes")
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main()
