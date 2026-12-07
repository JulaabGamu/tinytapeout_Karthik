"""lag_select: argmax over 4 averages, lowest index wins ties."""

import random

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def test_argmax_with_ties(dut):
    rng = random.Random(5)
    cases = [[0, 0, 0, 0], [5, 5, 1, 5], [1, 2, 2, 1], [32760] * 4, [0, 0, 0, 1]]
    for _ in range(5000):
        pool = [rng.randint(0, 32760) for _ in range(2)]
        cases.append([rng.choice(pool) for _ in range(4)])
    for avgs in cases:
        for i, a in enumerate(avgs):
            getattr(dut, f"avg{i}").value = a
        await Timer(1, unit="ns")
        assert int(dut.best.value) == avgs.index(max(avgs)), avgs
