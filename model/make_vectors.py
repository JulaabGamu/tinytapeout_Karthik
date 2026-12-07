"""Write the bus-level test vectors used by cocotb (and later the FPGA host).

Each scenario becomes model/vectors/<name>.csv with one row per bus write:

    addr,data,r0,r1,r2,r3,r4,r5,r6,r7,tick,status

r0..r7 / tick / status are what the ADAPTIVE=0 tile must show right after that
write (the cocotb test recomputes them live from rsa_model for either build).
"""

import csv
import os

from gen_synthetic import generate
from rsa_model import A_CFG0, A_CFG1, A_CTRL, A_RESP, A_RR_HI, A_RR_LO, RsaChip

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "vectors")

# name: (generator kwargs, L, H)
SCENARIOS = {
    "nominal": (dict(tau_s=0.32, seed=1), 20, 4),
    "fast_breathing": (dict(breath_hz=0.5, tau_s=0.2, rsa_amp=30, seed=2), 10, 4),
    "lag0": (dict(tau_s=0.0, seed=3), 0, 4),
    "lag31": (dict(tau_s=0.96, seed=4), 31, 4),
    "noisy_empty": (dict(resp_noise=8.0, rr_noise=20.0, breath_hz=0.35, seed=5), 8, 2),
}
DURATION_S = 60.0


def events_to_writes(events, lag, h):
    """Turn (t_ms, kind, value) events into host bus writes (addr, data)."""
    writes = [(A_CFG0, lag), (A_CFG1, h)]
    for _, kind, value in events:
        if kind == "RESP":
            writes.append((A_RESP, value & 0xFF))
        else:
            writes.append((A_RR_LO, value & 0xFF))
            writes.append((A_RR_HI, (value >> 8) & 0x0F))
    return writes


def with_ctrl_writes(writes):
    """Exercise CTRL: clear_status after every empty-window event, and one
    clear_stats in the middle of the run (lands mid-breath)."""
    chip = RsaChip(adaptive=False)
    out = []
    for i, (addr, data) in enumerate(writes):
        if i == len(writes) // 2:
            out.append((A_CTRL, 0x01))
            chip.write(A_CTRL, 0x01)
        before = chip.status
        out.append((addr, data))
        chip.write(addr, data)
        if chip.status and not before:
            out.append((A_CTRL, 0x02))
            chip.write(A_CTRL, 0x02)
    return out


def scenario_writes(name):
    kwargs, lag, h = SCENARIOS[name]
    writes = events_to_writes(generate(duration_s=DURATION_S, **kwargs), lag, h)
    return with_ctrl_writes(writes) if name == "noisy_empty" else writes


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for name in SCENARIOS:
        chip = RsaChip(adaptive=False)
        path = os.path.join(OUT_DIR, f"{name}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["addr", "data"] + [f"r{i}" for i in range(8)] + ["tick", "status"])
            for addr, data in scenario_writes(name):
                chip.write(addr, data)
                w.writerow([addr, data] + chip.read_all() + [chip.breath_tick, chip.status])
        t = chip.trackers[0]
        print(f"{name:15s} breaths={t.count:3d} rsa={t.rsa:4d} avg={t.avg / 8:7.2f} empty={t.empty}")


if __name__ == "__main__":
    main()
