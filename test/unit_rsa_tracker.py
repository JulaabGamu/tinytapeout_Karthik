"""rsa_tracker vs model.RsaTracker: outputs and internal windows after every event."""

import random

import cocotb
from cocotb.triggers import RisingEdge

from unit_common import pulse, start
from rsa_model import RsaTracker


def snapshot_rtl(dut):
    return tuple(int(getattr(dut, n).value) for n in (
        "rsa", "avg", "count", "tick", "empty", "min_insp", "max_exp", "seen_insp", "seen_exp"))


def snapshot_model(t):
    return (t.rsa, t.avg, t.count, t.tick, t.empty, t.min_insp, t.max_exp, t.seen_insp, t.seen_exp)


@cocotb.test()
async def test_random_breaths(dut):
    rng = random.Random(11)
    model = RsaTracker()
    await start(dut, ["ev_rr", "rr", "ev_resp", "delayed", "clear_stats", "clear_status"])
    delayed = 0
    breaths = 0  # completed breaths, counted by tick toggles (count is reset by clear_stats)
    empties = 0
    for i in range(20000):
        # Phase stream with breaths of random length; beats sparse enough that
        # some windows end up empty.
        if rng.random() < 0.08:
            delayed ^= 1
        dut.delayed.value = delayed
        tick_before, empty_before = model.tick, model.empty
        r = rng.random()
        if r < 0.15:
            rr = rng.choice([0, 4095, rng.randint(300, 2000)])
            await pulse(dut, ev_rr=1, rr=rr)
            model.rr(rr, delayed)
        elif r < 0.995:
            await pulse(dut, ev_resp=1)
            model.resp(delayed)
        elif r < 0.9975:
            await pulse(dut, clear_stats=1)
            model.clear_stats()
        else:
            await pulse(dut, clear_status=1)
            model.empty = 0
        assert snapshot_rtl(dut) == snapshot_model(model), f"event {i}"
        breaths += model.tick != tick_before
        empties += model.empty and not empty_before
        await RisingEdge(dut.clk)
    # coverage: the random stream really exercised both outcomes
    assert breaths > 200 and empties > 20, (breaths, empties)
