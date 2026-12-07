"""resp_phase vs model.RespPhase, every sample: s, phase, and the live extreme."""

import csv
import os
import random

import cocotb
from cocotb.triggers import RisingEdge

from unit_common import ROOT, pulse, signed, start
from rsa_model import INSP, RespPhase


async def run(dut, samples):
    model = RespPhase()
    await start(dut, ["en", "x", "hyst"])
    for i, (x, h) in enumerate(samples):
        await pulse(dut, en=1, x=x & 0xFF, hyst=h)
        model.step(x, h)
        ext = model.peak if model.phase == INSP else model.trough
        got = (signed(dut.s.value, 10), int(dut.phase.value), signed(dut.ext.value, 10))
        assert got == (model.s, model.phase, ext), f"sample {i} x={x} h={h}: got {got}"
        await RisingEdge(dut.clk)


@cocotb.test()
async def test_vector_stream(dut):
    """Respiration samples from every vector file, with each file's own H."""
    samples = []
    for name in ("nominal", "fast_breathing", "noisy_empty"):
        h = 0
        with open(os.path.join(ROOT, "model", "vectors", f"{name}.csv")) as f:
            for row in list(csv.reader(f))[1:]:
                addr, data = int(row[0]), int(row[1])
                if addr == 4:
                    h = data & 0xF
                elif addr == 2:
                    samples.append((data - 256 if data & 0x80 else data, h))
    await run(dut, samples)


@cocotb.test()
async def test_random_extremes(dut):
    rng = random.Random(7)
    samples = [(rng.choice([-128, 127, rng.randint(-128, 127)]), rng.randint(0, 15)) for _ in range(3000)]
    await run(dut, samples)
