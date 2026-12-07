"""lag_select: knee = lowest index whose average is >= max - max/8 (model RsaChip._knee)."""

import random

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def test_knee(dut):
    rng = random.Random(5)
    cases = [[0, 0, 0, 0], [5, 5, 1, 5], [1, 2, 2, 1], [32760] * 4, [0, 0, 0, 1],
             [7, 8, 8, 8], [6, 8, 8, 8], [0, 28659, 28660, 32760], [0, 28664, 0, 32760]]
    for _ in range(5000):
        top = rng.randint(0, 32760)
        # values clustered around the threshold to hit the >= boundary
        thr = top - (top >> 3)
        cases.append([rng.choice([top, thr, max(thr - 1, 0), rng.randint(0, top)]) for _ in range(4)])
    for avgs in cases:
        for i, a in enumerate(avgs):
            getattr(dut, f"avg{i}").value = a
        await Timer(1, unit="ns")
        top = max(avgs)
        knee = next(i for i, a in enumerate(avgs) if a >= top - (top >> 3))
        assert int(dut.best.value) == knee, avgs
