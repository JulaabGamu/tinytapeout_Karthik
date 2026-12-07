"""Figures for the README and SOP. Writes docs/fig_*.png (each well under 512 kB).

    .venv/bin/python model/plots.py
"""

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from gen_synthetic import generate  # noqa: E402
from make_vectors import events_to_writes  # noqa: E402
from rsa_model import A_RESP, A_RR_HI, RsaChip  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(os.path.dirname(HERE), "docs")
A = 60

plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "figure.dpi": 130})
INK, ACCENT, MUTED, SHADE = "#1f2937", "#2563eb", "#9ca3af", "#dbeafe"


def trace(tau_s=0.32, lag=16, seconds=40):
    """Run the model, recording per-sample s, phase, delayed phase and the beats."""
    chip = RsaChip()
    events = generate(duration_s=seconds, tau_s=tau_s, rsa_amp=A)
    t_resp, s, phase, delayed, beats, breaths = [], [], [], [], [], []
    i_ev = 0
    resp_events = [e for e in events]
    for addr, data in events_to_writes(resp_events, lag, 4):
        n = chip.trackers[0].count
        chip.write(addr, data)
        if addr == A_RESP:
            while resp_events[i_ev][1] != "RESP":
                i_ev += 1
            t = resp_events[i_ev][0] / 1000
            i_ev += 1
            t_resp.append(t)
            s.append(chip.resp_phase.s / 4)
            phase.append(chip.resp_phase.phase)
            delayed.append(chip.line.tap(lag))
            if chip.trackers[0].count != n:
                breaths.append((t, chip.trackers[0].rsa))
        elif addr == A_RR_HI:
            j = i_ev
            while resp_events[j][1] != "RR":
                j += 1
            beats.append((resp_events[j][0] / 1000, resp_events[j][2]))
            resp_events[j] = (resp_events[j][0], "DONE", 0)
    return t_resp, s, phase, delayed, beats, breaths


def fig_signals():
    t, s, phase, delayed, beats, breaths = trace()
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 4.6), sharex=True)
    for ax, bits, label in ((ax1, phase, "detected EXP"), (ax2, delayed, "delayed EXP (L = 16)")):
        ax.fill_between(t, 0, 1, where=[b == 1 for b in bits], step="post",
                        transform=ax.get_xaxis_transform(), color=SHADE, label=label, lw=0)
    ax1.plot(t, s, color=INK, lw=1.2, label="smoothed respiration s")
    ax1.set_ylabel("resp (counts)")
    ax1.legend(loc="lower right", bbox_to_anchor=(1, 1), frameon=False, ncol=2, fontsize=8)
    bt, rr = zip(*beats)
    ax2.plot(bt, rr, "o-", color=ACCENT, ms=3, lw=1, label="R-R interval")
    for tb, rsa in breaths:
        ax2.axvline(tb, color=MUTED, lw=0.6, ls=":")
    ax2.set_ylabel("R-R (ms)")
    ax2.set_xlabel("time (s)")
    ax2.legend(loc="lower right", bbox_to_anchor=(1, 1), frameon=False, ncol=2, fontsize=8)
    fig.suptitle("Phase detection and lag compensation (synthetic, A = 60 ms, tau = 0.32 s)",
                 x=0.01, ha="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "fig_signals.png"))


def mean_rsa(events, lag, cfg1=4):
    chip = RsaChip()
    rsas = []
    for addr, data in events_to_writes(events, lag, cfg1):
        n = chip.trackers[0].count
        chip.write(addr, data)
        if chip.trackers[0].count != n:
            rsas.append(chip.trackers[0].rsa)
    rsas = rsas[2:]
    return sum(rsas) / len(rsas)


def fig_rsa_vs_lag():
    fig, ax = plt.subplots(figsize=(7, 3.6))
    colors = ["#1e3a8a", "#2563eb", "#60a5fa", "#93c5fd"]
    for tau, c in zip((0.0, 0.32, 0.64, 0.96), colors):
        events = generate(tau_s=tau, rsa_amp=A, duration_s=180)
        lags = list(range(0, 32))
        # lag_div2: tap k means 2k samples (80 ms per step at 25 Hz)
        ys = [mean_rsa(events, k, cfg1=4 | 0x40) for k in lags]
        ax.plot([2 * k / 25 for k in lags], ys, color=c, lw=1.6, label=f"tau = {tau:.2f} s")
        ax.axvline(tau, color=c, lw=0.6, ls=":")
    ax.axhline(2 * A, color=MUTED, lw=0.8, ls="--")
    ax.text(2.45, 2 * A + 2, "2A", color=MUTED, ha="right", fontsize=8)
    ax.set_xlabel("lag (s)")
    ax.set_ylabel("mean per-breath RSA (ms)")
    ax.set_title("Peak-valley RSA rises to a 2A plateau once lag passes tau", loc="left", fontsize=10)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "fig_rsa_vs_lag.png"))


def fig_knee():
    taus = [0.0, 0.16, 0.32, 0.48, 0.64, 0.80, 0.96]
    fig, ax = plt.subplots(figsize=(6, 3.2))
    for seed, marker in ((1, "o"), (2, "s"), (3, "^")):
        picks = []
        for tau in taus:
            chip = RsaChip(adaptive=True)
            for addr, data in events_to_writes(generate(tau_s=tau, seed=seed, duration_s=180), 0, 4 | 0x50):
                chip.write(addr, data)
            picks.append(chip.best_lag * 16 / 25)   # tap index * 8 taps * 2 samples / 25 Hz
        ax.plot(taus, picks, marker=marker, color=ACCENT, alpha=0.7, lw=1, label=f"recording {seed}")
    ax.set_xlabel("true lag tau (s)")
    ax.set_ylabel("selected tap (s)")
    ax.set_yticks([0, 0.64, 1.28, 1.92])
    ax.set_title("Adaptive knee selection moves with tau", loc="left", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "fig_knee.png"))


if __name__ == "__main__":
    os.makedirs(DOCS, exist_ok=True)
    fig_signals()
    fig_rsa_vs_lag()
    fig_knee()
    for f in sorted(os.listdir(DOCS)):
        if f.startswith("fig_"):
            print(f, os.path.getsize(os.path.join(DOCS, f)) // 1024, "kB")
