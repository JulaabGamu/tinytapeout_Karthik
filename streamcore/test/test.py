# SPDX-FileCopyrightText: © 2026 Karthik
# SPDX-License-Identifier: Apache-2.0
"""StreamCore pin-level tests.

The RSA program is loaded through the bus pins, then every vector file is
replayed. After every write:
  * all 8 read registers + tick/status must equal the golden model (rsa_model)
  * for event writes, the number of cycles busy (uio_out[7]) stays high must
    equal the emulator's instruction count (cycle-for-cycle vs tools/emu.py)
"""

import csv
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge


def find_root():
    d = os.path.dirname(os.path.abspath(__file__))
    while not os.path.exists(os.path.join(d, "programs", "rsa.s")):
        parent = os.path.dirname(d)
        if parent == d:
            raise RuntimeError("programs/rsa.s not found above test/")
        d = parent
    return d


ROOT = find_root()
sys.path.insert(0, os.path.join(ROOT, "model"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from asm import assemble, load_writes  # noqa: E402
from emu import StreamCore  # noqa: E402
from rsa_model import A_CFG0, RsaChip  # noqa: E402

SCENARIOS = ["nominal", "fast_breathing", "lag0", "lag31", "noisy_empty"]
EVENT_ADDRS = (1, 2, 5)


class Host:
    def __init__(self, dut):
        self.dut = dut
        self.model = RsaChip()
        self.emu = StreamCore()
        self.writes = 0
        self.busy_cycles = {"RESP": [], "RR": [], "CTRL": []}

    async def start(self):
        cocotb.start_soon(Clock(self.dut.clk, 100, unit="ns").start())
        await self.reset()

    async def reset(self):
        d = self.dut
        d.ena.value = 1
        d.ui_in.value = 0
        d.uio_in.value = 0
        d.rst_n.value = 0
        await ClockCycles(d.clk, 5)
        d.rst_n.value = 1
        await ClockCycles(d.clk, 2)
        self.model.reset()
        self.emu.reset()
        with open(os.path.join(ROOT, "programs", "rsa.s")) as f:
            prog = assemble(f.read())
        for addr, data in load_writes(prog):
            await self.write(addr, data, check_cycles=False)

    def busy(self):
        return (int(self.dut.uio_out.value) >> 7) & 1

    async def write(self, addr, data, check_cycles=True):
        d = self.dut
        d.ui_in.value = data & 0xFF
        d.uio_in.value = (addr & 7) << 1
        await ClockCycles(d.clk, 1)
        d.uio_in.value = ((addr & 7) << 1) | 1
        # Count busy cycles from the strobe rise until the core halts.
        busy_count = 0
        for k in range(2000):
            await RisingEdge(d.clk)
            await ReadOnly()
            b = self.busy()
            busy_count += b
            if k >= 6 and not b:   # strobe held >= 3 clocks, core has halted
                break
        await FallingEdge(d.clk)   # leave the ReadOnly phase before driving pins
        d.uio_in.value = (addr & 7) << 1
        await ClockCycles(d.clk, 3)
        self.emu.write(addr, data)
        if addr != 6 and addr != 7:
            self.model.write(addr, data)
        self.writes += 1
        if addr in EVENT_ADDRS:
            kind = {1: "RR", 2: "RESP", 5: "CTRL"}[addr]
            self.busy_cycles[kind].append(busy_count)
            if check_cycles:
                assert busy_count == self.emu.last_cycles, \
                    f"write #{self.writes} {kind}: busy {busy_count} cycles, emulator {self.emu.last_cycles}"
        else:
            assert busy_count == 0

    async def read(self, addr):
        self.dut.uio_in.value = (addr & 7) << 1
        await ClockCycles(self.dut.clk, 1)
        return int(self.dut.uo_out.value)

    async def check(self, where):
        got = [await self.read(a) for a in range(8)]
        uio = int(self.dut.uio_out.value)
        got += [(uio >> 5) & 1, (uio >> 6) & 1]
        exp = self.model.read_all() + [self.model.breath_tick, self.model.status]
        assert got == exp, f"{where} after write #{self.writes}: got {got} exp {exp}"


def load_vectors(name):
    with open(os.path.join(ROOT, "model", "vectors", f"{name}.csv")) as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        addr, data = int(r[0]), int(r[1])
        if addr == A_CFG0:
            data = min(data & 0x1F, 15)
        out.append((addr, data))
    return out


@cocotb.test()
async def test_id_after_load(dut):
    host = Host(dut)
    await host.start()
    assert int(dut.uio_oe.value) == 0b1110_0000
    await host.check("after program load")


@cocotb.test()
async def test_vector_files(dut):
    host = Host(dut)
    await host.start()
    for name in SCENARIOS:
        await host.reset()
        for addr, data in load_vectors(name):
            await host.write(addr, data)
            await host.check(name)
        dut._log.info(f"{name}: all registers match the model, cycles match the emulator")
    for kind, c in host.busy_cycles.items():
        if c:
            dut._log.info(f"{kind}: max {max(c)} cycles, mean {sum(c) / len(c):.1f}")
