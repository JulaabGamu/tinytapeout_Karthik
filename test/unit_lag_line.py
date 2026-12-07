"""lag_line vs model.LagLine: the whole line and the tap mux, every sample."""

import random

import cocotb
from cocotb.triggers import RisingEdge

from unit_common import pulse, start
from rsa_model import LagLine


@cocotb.test()
async def test_random_bits_and_taps(dut):
    rng = random.Random(3)
    model = LagLine()
    await start(dut, ["en", "phase_in", "tap"])
    for i in range(2000):
        bit = rng.randint(0, 1)
        tap = rng.randint(0, 31)
        dut.tap.value = tap
        await pulse(dut, en=1, phase_in=bit)
        model.push(bit)
        assert int(dut.line.value) == model.bits, f"step {i}"
        assert int(dut.tap_out.value) == model.tap(tap), f"step {i} tap {tap}"
        await RisingEdge(dut.clk)
        # en low: the line must hold
        await pulse(dut, en=0, phase_in=1 - bit)
        assert int(dut.line.value) == model.bits
        await RisingEdge(dut.clk)
