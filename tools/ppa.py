"""Pull PPA numbers for the comparison table from GitHub Actions GDS runs.

    python tools/ppa.py <run_id>[=label] ...

Downloads each run's GDS_logs artifact (needs `gh` logged in) and prints one
row per run from runs/wokwi/final/metrics.json and the run's info.yaml tiles.
Max clock at the slow (max_ss_125C_3v00) and typical (max_tt_025C_3v30) corners:
    critical path = CLOCK_PERIOD - worst setup slack,  fmax = 1 / critical path.
This is the fmax of the netlist the flow built for CLOCK_PERIOD. With a loose
constraint the tools stop optimising early, so it understates what the RTL
could reach if hardened for speed. Compare designs at the same CLOCK_PERIOD.
Power is the flow's estimate at CLOCK_PERIOD with default switching activity,
so it is a relative number between designs, not a wearable power figure.
"""

import json
import os
import subprocess
import sys
import tempfile

SLOW = "max_ss_125C_3v00"
TYP = "max_tt_025C_3v30"


def fetch(run_id, dest):
    subprocess.run(["gh", "run", "download", str(run_id), "-n", "GDS_logs", "-D", dest],
                   check=True, capture_output=True)
    for root, _, files in os.walk(dest):
        if "metrics.json" in files and root.endswith(os.path.join("final")):
            return os.path.join(root, "metrics.json")
    raise FileNotFoundError(f"no final/metrics.json in run {run_id}")


def clock_period(metrics_path):
    run_dir = os.path.dirname(os.path.dirname(metrics_path))
    with open(os.path.join(run_dir, "resolved.json")) as f:
        return float(json.load(f)["CLOCK_PERIOD"])


def row(run_id, label):
    with tempfile.TemporaryDirectory() as tmp:
        path = fetch(run_id, tmp)
        with open(path) as f:
            m = json.load(f)
        period = clock_period(path)
    def fmax(corner):
        return round(1000 / (period - m[f"timing__setup__ws__corner:{corner}"]), 1)
    return {
        "design": label,
        "core_um2": m["design__core__area"],
        "util_pct": round(100 * m["design__instance__utilization"], 1),
        # stdcell counts/areas already exclude fill; drop tap/endcap (physical-only)
        "stdcells": m["design__instance__count__stdcell"]
        - m.get("design__instance__count__class:tap_cell", 0)
        - m.get("design__instance__count__class:endcap_cell", 0),
        "flops": m["design__instance__count__class:sequential_cell"],
        "cell_area_um2": round(m["design__instance__area__stdcell"]
                               - m.get("design__instance__area__class:tap_cell", 0)
                               - m.get("design__instance__area__class:endcap_cell", 0)),
        "fmax_ss_MHz": fmax(SLOW),
        "fmax_tt_MHz": fmax(TYP),
        "setup_vio": m["timing__setup_vio__count"],
        "hold_vio": m["timing__hold_vio__count"],
        "drc": m.get("magic__drc_error__count"),
        "lvs": m.get("design__lvs_error__count"),
        "power_mW": round(1000 * m["power__total"], 3),
        "period_ns": period,
    }


if __name__ == "__main__":
    rows = []
    for arg in sys.argv[1:]:
        run_id, _, label = arg.partition("=")
        rows.append(row(run_id, label or run_id))
    keys = list(rows[0])
    print("| " + " | ".join(keys) + " |")
    print("|" + "---|" * len(keys))
    for r in rows:
        print("| " + " | ".join(str(r[k]) for k in keys) + " |")
