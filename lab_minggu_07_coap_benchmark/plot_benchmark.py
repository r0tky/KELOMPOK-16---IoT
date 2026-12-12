import argparse
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

PROTOCOL_ORDER = [
    "HTTP POST (Close)",
    "HTTP POST (Keep-Alive)",
    "MQTT QoS 0",
    "MQTT QoS 1",
    "CoAP CON",
    "CoAP NON",
]


def plot_rtt(df: pd.DataFrame, out_path: str) -> None:
    scenarios = list(dict.fromkeys(df["label"].tolist()))
    fig, axes = plt.subplots(1, len(scenarios), figsize=(6 * len(scenarios), 5), sharey=False)
    if len(scenarios) == 1:
        axes = [axes]

    x = np.arange(len(PROTOCOL_ORDER))
    width = 0.36

    for ax, scenario in zip(axes, scenarios):
        sub = df[df["label"] == scenario].set_index("protocol")
        p50_vals = [float(sub.loc[p, "p50_ms"]) if p in sub.index and pd.notna(sub.loc[p, "p50_ms"]) else 0.0 for p in PROTOCOL_ORDER]
        p95_vals = [float(sub.loc[p, "p95_ms"]) if p in sub.index and pd.notna(sub.loc[p, "p95_ms"]) else 0.0 for p in PROTOCOL_ORDER]

        bars1 = ax.bar(x - width / 2, p50_vals, width, label="P50 RTT (ms)", color="#2b6cb0")
        bars2 = ax.bar(x + width / 2, p95_vals, width, label="P95 RTT (ms)", color="#dd6b20")

        ax.set_title(scenario, fontsize=10, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels(PROTOCOL_ORDER, rotation=28, ha="right", fontsize=8)
        ax.set_ylabel("RTT (ms)")
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.legend(fontsize=8)

        for bar in list(bars1) + list(bars2):
            h = bar.get_height()
            if h > 0:
                ax.annotate(
                    f"{h:.1f}",
                    xy=(bar.get_x() + bar.get_width() / 2, h),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7,
                )

    fig.suptitle("Perbandingan P50 vs P95 RTT (ms) pada Skenario A, B, dan C", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_delivery(df: pd.DataFrame, out_path: str) -> None:
    scenarios = list(dict.fromkeys(df["label"].tolist()))
    x = np.arange(len(PROTOCOL_ORDER))
    width = 0.25 if len(scenarios) >= 3 else 0.35
    colors = ["#2f855a", "#d69e2e", "#c53030", "#3182ce"]

    fig, ax = plt.subplots(figsize=(10, 5.5))
    offset_start = -(len(scenarios) - 1) / 2.0

    for idx, scenario in enumerate(scenarios):
        sub = df[df["label"] == scenario].set_index("protocol")
        vals = [float(sub.loc[p, "delivery_pct"]) if p in sub.index and pd.notna(sub.loc[p, "delivery_pct"]) else 0.0 for p in PROTOCOL_ORDER]
        pos = x + (offset_start + idx) * width
        bars = ax.bar(pos, vals, width, label=scenario, color=colors[idx % len(colors)])
        for bar in bars:
            h = bar.get_height()
            ax.annotate(
                f"{h:.1f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=7,
            )

    ax.set_title("Perbandingan Delivery Ratio (%) pada Skenario A, B, dan C", fontsize=12, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(PROTOCOL_ORDER, rotation=20, ha="right")
    ax.set_ylabel("Delivery Ratio (%)")
    ax.set_ylim(0, 112)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Buat grafik P50/P95 RTT dan Delivery Ratio dari benchmark_results.csv")
    parser.add_argument("--input", default="benchmark_results.csv", help="Path CSV hasil benchmark")
    parser.add_argument("--out-dir", default="charts", help="Direktori output PNG grafik")
    args = parser.parse_args()

    if not os.path.exists(args.input):
        raise FileNotFoundError(f"File CSV tidak ditemukan: {args.input}")

    os.makedirs(args.out_dir, exist_ok=True)
    df = pd.read_csv(args.input)

    rtt_png = os.path.join(args.out_dir, "rtt_p50_p95.png")
    del_png = os.path.join(args.out_dir, "delivery_ratio.png")
    plot_rtt(df, rtt_png)
    plot_delivery(df, del_png)
    print(f"Grafik tersimpan:\n- {rtt_png}\n- {del_png}")


if __name__ == "__main__":
    main()
