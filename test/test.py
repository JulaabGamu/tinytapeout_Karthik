# SPDX-FileCopyrightText: © 2026 Karthik
# SPDX-License-Identifier: Apache-2.0
"""Pin-level integration tests for the RSA Vagal-Tone Engine.

The DUT is driven exactly like a host would (wr_strobe / addr / data on the TT
pins) and every read register plus uio_out[6:5] is compared against the golden
model after every write. Only pins are touched, so the same tests run on the
gate-level netlist in CI.
"""

import csv
import os
import re
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "model"))

from rsa_model import (  # noqa: E402
    A_CFG0, A_CFG1, A_CTRL, A_RESP, A_RR_HI, A_RR_LO, RsaChip,
)

VECTOR_DIR = os.path.join(ROOT, "model", "vectors")
SCENARIOS = ["nominal", "fast_breathing", "lag0", "lag31", "noisy_empty"]


def adaptive_build():
    env = os.environ.get("RSA_ADAPTIVE")
    if env is not None:
        return env == "1"
    with open(os.path.join(ROOT, "src", "project.v")) as f:
        m = re.search(r"^`define RSA_ADAPTIVE (\d)", f.read(), re.M)
    return m is not None and m.group(1) == "1"


ADAPTIVE = adaptive_build()


class Host:
    """Drives the TT pins like the RP2040 / UART bridge would, mirrored in the model."""

    def __init__(self, dut):
        self.dut = dut
        self.model = RsaChip(adaptive=ADAPTIVE)
        self.writes = 0

    async def start(self):
        cocotb.start_soon(Clock(self.dut.clk, 100, unit="ns").start())  # 10 MHz
        await self.reset()

    async def reset(self):
        self.dut.ena.value = 1
        self.dut.ui_in.value = 0
        self.dut.uio_in.value = 0
        self.dut.rst_n.value = 0
        await ClockCycles(self.dut.clk, 5)
        self.dut.rst_n.value = 1
        await ClockCycles(self.dut.clk, 2)
        self.model.reset()

    async def write(self, addr, data, high=3, low=3):
        self.dut.ui_in.value = data & 0xFF
        self.dut.uio_in.value = (addr & 7) << 1
        await ClockCycles(self.dut.clk, 1)
        self.dut.uio_in.value = ((addr & 7) << 1) | 1
        await ClockCycles(self.dut.clk, high)
        self.dut.uio_in.value = (addr & 7) << 1
        await ClockCycles(self.dut.clk, low)
        self.model.write(addr, data)
        self.writes += 1

    async def read(self, addr):
        self.dut.uio_in.value = (addr & 7) << 1
        await ClockCycles(self.dut.clk, 1)
        return int(self.dut.uo_out.value)

    async def check(self, where=""):
        got = [await self.read(a) for a in range(8)]
        exp = self.model.read_all()
        uio = int(self.dut.uio_out.value)
        got_tick, got_status = (uio >> 5) & 1, (uio >> 6) & 1
        if got != exp or got_tick != self.model.breath_tick or got_status != self.model.status:
            names = ["RSA_LO", "STAT", "AVG_LO", "AVG_HI", "COUNT", "S", "PHASE", "ID"]
            diffs = [f"{n}: got {g:#04x} exp {e:#04x}" for n, g, e in zip(names, got, exp) if g != e]
            if got_tick != self.model.breath_tick:
                diffs.append(f"tick: got {got_tick} exp {self.model.breath_tick}")
            if got_status != self.model.status:
                diffs.append(f"status: got {got_status} exp {self.model.status}")
            raise AssertionError(f"{where} after write #{self.writes}: " + "; ".join(diffs))

    async def rr(self, value):
        await self.write(A_RR_LO, value & 0xFF)
        await self.write(A_RR_HI, (value >> 8) & 0xF)


def load_vectors(name):
    with open(os.path.join(VECTOR_DIR, f"{name}.csv")) as f:
        rows = list(csv.reader(f))[1:]
    return [[int(v) for v in r] for r in rows]


async def replay(host, name, cfg1_or=0):
    for row in load_vectors(name):
        addr, data = row[0], row[1]
        if addr == A_CFG1:
            data |= cfg1_or
        await host.write(addr, data)
        await host.check(name)
        # Guard against stale vector files: the plain build must match the CSV too.
        if not ADAPTIVE and cfg1_or == 0:
            assert host.model.read_all() + [host.model.breath_tick, host.model.status] == row[2:], \
                f"{name}: model disagrees with committed vectors; rerun model/make_vectors.py"


@cocotb.test()
async def test_reset_and_id(dut):
    host = Host(dut)
    await host.start()
    assert int(dut.uio_oe.value) == 0b0110_0000
    assert await host.read(7) == 0xA5
    await host.check("reset")


@cocotb.test()
async def test_vector_files(dut):
    host = Host(dut)
    await host.start()
    for name in SCENARIOS:
        await host.reset()
        await replay(host, name)
        dut._log.info(f"{name}: {host.model.trackers[host.model.sel()].count} breaths, all registers match")


@cocotb.test()
async def test_adaptive_config_bits(dut):
    """adaptive_en / use_best_lag / lag_div2 combinations (adaptive bits are
    ignored by the single build, which must still match the model)."""
    host = Host(dut)
    await host.start()
    for cfg in (0x10, 0x30, 0x40, 0x70):
        await host.reset()
        await replay(host, "nominal", cfg1_or=cfg)
        dut._log.info(f"cfg1|={cfg:#x}: best_lag={host.model.best_lag}")


@cocotb.test()
async def test_edge_cases(dut):
    host = Host(dut)
    await host.start()

    # RR writes before any RESP sample, at both extremes.
    await host.rr(0)
    await host.check("rr0 before resp")
    await host.rr(4095)
    await host.check("rr4095 before resp")

    # Extreme respiration samples, extreme hysteresis and lag.
    for lag, h in ((0, 0), (31, 15), (0, 15), (31, 0)):
        await host.write(A_CFG0, lag)
        await host.write(A_CFG1, h)
        for x in [127] * 12 + [-128 & 0xFF] * 12 + [127] * 12:
            await host.write(A_RESP, x)
            await host.check(f"L={lag} H={h}")
            await host.rr(4095 if x == 127 else 0)
            await host.check(f"L={lag} H={h} rr")

    # A breath with no beats in one window -> empty flag, no result; then clear it.
    await host.write(A_CFG0, 0)
    await host.write(A_CFG1, 2)
    for x in [100] * 20 + [-100 & 0xFF] * 20 + [100] * 20:
        await host.write(A_RESP, x)
    await host.check("empty window")
    await host.write(A_CTRL, 0x02)
    await host.check("clear_status")

    # Reset in the middle of a breath.
    for x in [100] * 10 + [-100 & 0xFF] * 5:
        await host.write(A_RESP, x)
        await host.rr(700)
    await host.reset()
    await host.check("mid-breath reset")

    # clear_stats in the middle of a breath, after some results exist.
    for x in ([120] * 15 + [-120 & 0xFF] * 15) * 3:
        await host.write(A_RESP, x)
        await host.rr(600 if x == 120 else 900)
    await host.check("before clear_stats")
    await host.write(A_RESP, 120)
    await host.write(A_CTRL, 0x01)
    await host.check("clear_stats")
    await host.write(A_CTRL, 0x03)
    await host.check("clear both")

    # Unused addresses 6 and 7 do nothing.
    await host.write(6, 0xFF)
    await host.write(7, 0xFF)
    await host.check("writes to 6/7")


@cocotb.test()
async def test_min_strobe_spacing(dut):
    """Back-to-back writes at the minimum legal spacing (3 clocks high, 3 low)."""
    host = Host(dut)
    await host.start()
    rows = load_vectors("nominal")[:600]
    for row in rows:
        await host.write(row[0], row[1], high=3, low=3)
    await host.check("min spacing burst")
