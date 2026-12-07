"""StreamCore emulator running programs/rsa.s must match the golden model bit
for bit on every read register after every bus write (lag limited to 0..15)."""

import csv
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "model"))
sys.path.insert(0, HERE)

from asm import assemble, load_writes  # noqa: E402
from emu import StreamCore  # noqa: E402
from rsa_model import A_CFG0, A_CTRL, A_RESP, A_RR_HI, A_RR_LO, RsaChip  # noqa: E402

SCENARIOS = ["nominal", "fast_breathing", "lag0", "lag31", "noisy_empty"]


def program():
    with open(os.path.join(ROOT, "programs", "rsa.s")) as f:
        return assemble(f.read())


def fresh_core():
    core = StreamCore()
    for addr, data in load_writes(program()):
        core.write(addr, data)
    return core


def vector_writes(name):
    with open(os.path.join(ROOT, "model", "vectors", f"{name}.csv")) as f:
        rows = list(csv.reader(f))[1:]
    writes = []
    for r in rows:
        addr, data = int(r[0]), int(r[1])
        if addr == A_CFG0:
            data = min(data & 0x1F, 15)   # StreamCore lag range is 0..15
        writes.append((addr, data))
    return writes


def compare(core, model, writes, where):
    for i, (addr, data) in enumerate(writes):
        core.write(addr, data)
        model.write(addr, data)
        got = core.read_all() + [core.breath_tick, core.status]
        exp = model.read_all() + [model.breath_tick, model.status]
        assert got == exp, f"{where} write #{i} ({addr},{data:#x}): got {got} exp {exp}"


@pytest.mark.parametrize("name", SCENARIOS)
def test_vectors_bit_exact(name):
    core, model = fresh_core(), RsaChip()
    compare(core, model, vector_writes(name), name)
    assert model.trackers[0].count > 0


def test_random_streams_all_lags():
    rng = random.Random(9)
    for lag in range(16):
        core, model = fresh_core(), RsaChip()
        writes = [(A_CFG0, lag), (4, rng.randint(0, 15))]
        for _ in range(1500):
            r = rng.random()
            if r < 0.8:
                writes.append((A_RESP, rng.choice([0x7F, 0x80, rng.randint(0, 255)])))
            elif r < 0.97:
                rr = rng.choice([0, 4095, rng.randint(300, 2000)])
                writes += [(A_RR_LO, rr & 0xFF), (A_RR_HI, rr >> 8)]
            else:
                writes.append((A_CTRL, rng.randint(0, 3)))
        compare(core, model, writes, f"random L={lag}")


def test_program_fits_and_cycle_counts():
    p = program()
    core = fresh_core()
    for name in SCENARIOS:
        for addr, data in vector_writes(name):
            core.write(addr, data)
    log = core.cycle_log
    print(f"\nprogram {len(p['words'])} words; entries {p['entries']}")
    for kind in ("RESP", "RR", "CTRL"):
        if log[kind]:
            print(f"{kind:5s} cycles: max {max(log[kind])}, mean {sum(log[kind]) / len(log[kind]):.1f}")
    assert len(p["words"]) <= 128
