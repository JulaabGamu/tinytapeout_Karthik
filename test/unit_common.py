"""Shared helpers for the per-module unit tests."""

import os
import sys

from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "model"))


def signed(value, bits):
    v = int(value)
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


async def start(dut, inputs):
    """Start the clock, zero the given inputs and apply a synchronous reset."""
    Clock(dut.clk, 100, unit="ns").start()
    for name in inputs:
        getattr(dut, name).value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def pulse(dut, **signals):
    """Drive the given inputs for exactly one clock edge, then zero the 1-bit strobes."""
    for name, value in signals.items():
        getattr(dut, name).value = value
    await RisingEdge(dut.clk)
    for name, value in signals.items():
        if name.startswith(("en", "ev_", "clear_")):
            getattr(dut, name).value = 0
    await ReadOnly()
