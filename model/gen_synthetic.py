"""Synthetic RR + respiration generator with known RSA amplitude A and lag tau.

Physiology being faked: breathing in speeds the heart up (RR gets shorter),
breathing out slows it down (RR gets longer). The heart responds tau seconds
after the breath. So with respiration r(t) in [-1, 1] (+1 = end of inhale):

    RR(t) = RR0 - A * r(t - tau) + noise

Peak-valley RSA over one breath is then about 2A (max RR minus min RR).

Output: time-ordered events (t_ms, kind, value), kind in {"RESP", "RR"}.
RESP values are signed 8-bit samples at fs Hz; RR values are integer ms.
"""

import argparse
import csv
import math

import numpy as np


def generate(
    duration_s=120.0,
    fs=25,
    breath_hz=0.2,
    breath_jitter=0.1,
    resp_amp=90,
    resp_noise=2.0,
    rr0=850,
    rsa_amp=60,
    tau_s=0.64,
    rr_noise=4.0,
    seed=1,
):
    rng = np.random.default_rng(seed)

    # Respiration phase on a 1 ms grid. Breath rate wanders slowly (random walk
    # on frequency, clipped to +/- breath_jitter relative).
    dt = 0.001
    n = int(duration_s / dt) + int(5 / dt)
    walk = np.cumsum(rng.normal(0, 1, n)) * 2e-4
    freq = breath_hz * (1 + np.clip(walk, -breath_jitter, breath_jitter))
    theta = 2 * math.pi * np.cumsum(freq) * dt

    def r_at(t):
        """Clean normalized respiration at time t (s). -sin so a breath starts at a trough."""
        i = int(round(t / dt))
        i = min(max(i, 0), n - 1)
        return -math.cos(theta[i])

    events = []

    # Respiration samples
    for k in range(int(duration_s * fs)):
        t = k / fs
        x = resp_amp * r_at(t) + rng.normal(0, resp_noise)
        x = int(np.clip(round(x), -128, 127))
        events.append((int(round(t * 1000)), "RESP", x))

    # Heartbeats: each RR interval is set by respiration tau seconds earlier.
    t = 0.3
    while True:
        rr = rr0 - rsa_amp * r_at(t - tau_s) + rng.normal(0, rr_noise)
        rr = int(np.clip(round(rr), 0, 4095))
        t += rr / 1000.0
        if t >= duration_s:
            break
        events.append((int(round(t * 1000)), "RR", rr))

    # Stable sort: at equal timestamps RESP comes first (it was appended first).
    events.sort(key=lambda e: e[0])
    return events


def write_csv(events, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_ms", "type", "value"])
        w.writerows(events)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="synthetic.csv")
    p.add_argument("--A", type=float, default=60)
    p.add_argument("--tau", type=float, default=0.64)
    p.add_argument("--seconds", type=float, default=120)
    a = p.parse_args()
    write_csv(generate(duration_s=a.seconds, rsa_amp=a.A, tau_s=a.tau), a.out)
