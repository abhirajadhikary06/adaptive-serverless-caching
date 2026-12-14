"""
Generates Figure 8: Capacity-Constrained SOTA Cache Replacement & Admission Comparison
Reads benchmarks/analysis/sota_capacity_study.csv and exports zero-grid,
IEEE/ACM publication-ready PNG and PDF figures.
"""

import os
import logging
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

ANALYSIS_DIR = os.path.dirname(os.path.abspath(__file__))

plt.rcParams.update({
    "figure.facecolor": "#ffffff",
    "axes.facecolor": "#ffffff",
    "axes.edgecolor": "#1e293b",
    "axes.linewidth": 1.2,
    "axes.grid": False,
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "font.size": 10.0,
    "axes.labelsize": 11.0,
    "axes.labelweight": "bold",
    "axes.titlesize": 11.5,
    "axes.titleweight": "bold",
    "xtick.labelsize": 10.0,
    "ytick.labelsize": 10.0,
    "legend.fontsize": 9.5,
    "legend.frameon": False,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})

POLICY_STYLES = {
    "LRU (E4)": {"color": "#64748b", "marker": "s", "ls": "--", "lw": 2.0},
    "LFU": {"color": "#0284c7", "marker": "^", "ls": "-.", "lw": 2.0},
    "ARC": {"color": "#059669", "marker": "D", "ls": "-", "lw": 2.2},
    "W-TinyLFU": {"color": "#7c3aed", "marker": "o", "ls": "-", "lw": 2.6},
    "E5-Adaptive": {"color": "#d97706", "marker": "P", "ls": "-", "lw": 2.4},
}


def despine(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#1e293b")
    ax.spines["bottom"].set_color("#1e293b")
    ax.tick_params(colors="#1e293b", direction="out", width=1.1)


def plot_sota_capacity_figure():
    csv_path = os.path.join(ANALYSIS_DIR, "sota_capacity_study.csv")
    df = pd.read_csv(csv_path)
    summary = df.groupby(["workload", "capacity", "policy"], as_index=False).agg({
        "l1_hit_ratio": "mean",
        "l1_evictions": "mean",
    })

    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.4), sharey=True)
    titles = {
        "zipfian": "(a) Pure Zipfian Workload ($\\alpha = 1.2$, $K = 100$)",
        "zipf_scan": "(b) Zipfian + 25% Scan Pollution ($K = 100$)",
    }

    for ax, w_type in zip(axes, ["zipfian", "zipf_scan"]):
        despine(ax)
        sub = summary[summary["workload"] == w_type]
        for policy, st in POLICY_STYLES.items():
            p_df = sub[sub["policy"] == policy].sort_values("capacity")
            ax.plot(
                p_df["capacity"],
                p_df["l1_hit_ratio"],
                label=policy,
                color=st["color"],
                marker=st["marker"],
                linestyle=st["ls"],
                linewidth=st["lw"],
                markersize=7,
            )

        ax.set_title(titles[w_type])
        ax.set_xlabel("L1 Cache Capacity $C$ (entries, $C/K \\in [0.1, 0.5]$)")
        ax.set_xticks([10, 20, 30, 50])
        ax.set_xticklabels(["10\n(10%)", "20\n(20%)", "30\n(30%)", "50\n(50%)"])
        ax.set_ylim(15, 80)

    axes[0].set_ylabel("L1 Cache Hit Ratio (%)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=5)
    fig.suptitle("Figure 8: Capacity-Constrained L1 Hit Ratio vs. SOTA Replacement Policies", y=1.02, fontweight="bold")

    plt.tight_layout()
    png_out = os.path.join(ANALYSIS_DIR, "fig8_sota_capacity_comparison.png")
    pdf_out = os.path.join(ANALYSIS_DIR, "fig8_sota_capacity_comparison.pdf")
    plt.savefig(png_out)
    plt.savefig(pdf_out)
    plt.close()
    logger.info(f"Generated Fig 8: {png_out} and {pdf_out}")


if __name__ == "__main__":
    plot_sota_capacity_figure()
