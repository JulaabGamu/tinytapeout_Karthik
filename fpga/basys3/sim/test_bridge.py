"""Plays the PC: sends bridge commands bit-by-bit on rx, decodes tx, and checks
the dumps against the golden-model vectors with replay.py's own check()."""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from replay import VECTORS, check, load  # noqa: E402

CPB = int(os.environ.get("CPB", "4"))


class SimLink:
    def __init__(self, dut):
        self.dut = dut

    async def send(self, data):
        for b in data:
            for bit in [0] + [(b >> i) & 1 for i in range(8)] + [1]:
                self.dut.rx.value = bit
                await ClockCycles(self.dut.clk, CPB)

    async def recv(self, n):
        out = []
        for _ in range(n):
            while int(self.dut.tx.value) == 1:
                await RisingEdge(self.dut.clk)
            await ClockCycles(self.dut.clk, CPB // 2 + CPB)   # middle of bit 0
            v = 0
            for i in range(8):
                v |= int(self.dut.tx.value) << i
                await ClockCycles(self.dut.clk, CPB)
            assert int(self.dut.tx.value) == 1, "missing stop bit"
            out.append(v)
        return out

    async def cmd(self, data):
        rx_task = cocotb.start_soon(self.recv(9))
        await self.send(data)
        d = await rx_task
        return d[:8], d[8] & 1, (d[8] >> 1) & 1


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 100, unit="ns").start())
    dut.rx.value = 1
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await FallingEdge(dut.clk)
    return SimLink(dut)


async def replay(dut, name, limit=None):
    link = await setup(dut)
    regs, tick, status = await link.cmd(b"Z")
    assert regs[7] == 0xA5 and not any(regs[:5]) and not tick and not status, regs
    rows = load(os.path.join(VECTORS, name + ".csv"))[:limit]
    for n, row in enumerate(rows):
        regs, tick, status = await link.cmd(bytes([ord("W"), row["addr"], row["data"]]))
        errs = check(row, regs, tick, status)
        assert not errs, f"{name} write #{n}: {errs}"
    # garbage bytes are ignored and 'R' resyncs
    await link.send(b"\x00Q")
    regs2, _, _ = await link.cmd(b"R")
    assert regs2 == regs
    dut._log.info(f"{name}: {len(rows)} writes match the golden model through the bridge")


@cocotb.test()
async def nominal(dut):
    await replay(dut, "nominal")


@cocotb.test()
async def noisy_empty(dut):
    await replay(dut, "noisy_empty")


@cocotb.test()
async def short(dut):
    """First 60 writes only: used with CPB=87 to check the real 115200-baud divisor."""
    await replay(dut, "nominal", limit=60)
