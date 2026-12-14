"""Drive-time validation plots: actual vs modeled distributions, residuals."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import gaussian_kde

from .experience_modifier import lookup_modifier


TIME_ORDER = ["overnight", "morning_rush", "midday", "evening_rush", "evening"]


def _maybe_save(fig, save_path):
    if save_path is not None:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=150, bbox_inches="tight")


def summary_stats(val_df: pd.DataFrame, percentiles=(50, 75, 90)) -> pd.DataFrame:
    """Mean / median / pXX of actual + raw predicted travel times."""
    stats = pd.DataFrame({
        "actual_travel_min": val_df["actual_travel_min"].describe(
            percentiles=[p / 100 for p in percentiles]
        ),
        "predicted_travel_min": val_df["predicted_travel_min"].describe(
            percentiles=[p / 100 for p in percentiles]
        ),
    })
    rename_map = {"50%": "median"}
    for p in percentiles:
        if p != 50:
            rename_map[f"{p}%"] = f"p{p}"
    keep = ["mean", "50%"] + [f"{p}%" for p in percentiles if p != 50]
    return stats.loc[keep].rename(index=rename_map)


def precalibration_chart(val_df: pd.DataFrame, mod_table: pd.DataFrame,
                         save_path=None):
    """3-panel pre-calibration validation: KDE, ratio hist, ratio by time segment."""
    med_ratio = val_df["ratio"].median()

    fig, axes = plt.subplots(1, 3, figsize=(16, 5))

    clip = (0, 20)
    for col, label, color in [
        ("actual_travel_min", "Actual", "#e8603c"),
        ("predicted_travel_min", "Modeled (raw)", "steelblue"),
    ]:
        data = val_df[col].clip(*clip)
        xs = np.linspace(*clip, 300)
        kde = gaussian_kde(data, bw_method=0.15)
        axes[0].plot(xs, kde(xs), label=label, color=color, linewidth=2)
        axes[0].axvline(data.median(), color=color, linestyle="--", linewidth=1, alpha=0.7)
    axes[0].set_xlabel("Travel time (min)")
    axes[0].set_ylabel("Density")
    axes[0].set_title("Actual vs modeled distribution")
    axes[0].legend()
    axes[0].grid(True, alpha=0.3)

    axes[1].hist(val_df["ratio"].clip(0.3, 3.0), bins=40, color="#7f7f7f",
                 alpha=0.75, edgecolor="none")
    axes[1].axvline(1.0, color="black", linewidth=1.5, linestyle="--", label="ratio = 1.0")
    axes[1].axvline(med_ratio, color="#e8603c", linewidth=1.5, linestyle="-",
                    label=f"median = {med_ratio:.2f}")
    axes[1].set_xlabel("Ratio (actual / modeled)")
    axes[1].set_ylabel("Incident count")
    axes[1].set_title("Actual / modeled ratio")
    axes[1].legend()
    axes[1].grid(True, alpha=0.3)

    tb_order = [t for t in TIME_ORDER if t in val_df["time_bucket"].unique()]
    positions_wkd, positions_wke = [], []
    data_wkd, data_wke = [], []
    for i, bucket in enumerate(tb_order):
        wkd = val_df.loc[(val_df["time_bucket"] == bucket) &
                          (val_df["day_type"] == "weekday"), "ratio"].clip(0.3, 3.0)
        wke = val_df.loc[(val_df["time_bucket"] == bucket) &
                          (val_df["day_type"] == "weekend"), "ratio"].clip(0.3, 3.0)
        positions_wkd.append(i * 2.5 - 0.35)
        positions_wke.append(i * 2.5 + 0.35)
        data_wkd.append(wkd.values)
        data_wke.append(wke.values)

    bp1 = axes[2].boxplot(data_wkd, positions=positions_wkd, widths=0.55, patch_artist=True,
                          boxprops=dict(facecolor="#4e79a7", alpha=0.75),
                          medianprops=dict(color="white", linewidth=1.5),
                          whiskerprops=dict(color="#4e79a7"), capprops=dict(color="#4e79a7"),
                          flierprops=dict(marker=".", markersize=2, alpha=0.3, color="#4e79a7"))
    bp2 = axes[2].boxplot(data_wke, positions=positions_wke, widths=0.55, patch_artist=True,
                          boxprops=dict(facecolor="#e15759", alpha=0.75),
                          medianprops=dict(color="white", linewidth=1.5),
                          whiskerprops=dict(color="#e15759"), capprops=dict(color="#e15759"),
                          flierprops=dict(marker=".", markersize=2, alpha=0.3, color="#e15759"))
    axes[2].axhline(1.0, color="black", linestyle="--", linewidth=1, alpha=0.6)
    axes[2].set_xticks([i * 2.5 for i in range(len(tb_order))])
    axes[2].set_xticklabels([b.replace("_", "\n") for b in tb_order], fontsize=8)
    axes[2].set_ylabel("Ratio (actual / modeled)")
    axes[2].set_title("Ratio by time-of-day segment")
    axes[2].legend([bp1["boxes"][0], bp2["boxes"][0]], ["Weekday", "Weekend"],
                   loc="upper right", fontsize=8)
    axes[2].grid(True, alpha=0.3, axis="y")

    plt.suptitle(
        f"Drive-time validation — {len(val_df):,} incidents matched to modeled times\n"
        f"Median ratio {med_ratio:.2f}× aligns with experience modifier range "
        f"{mod_table['global_modifier'].min():.2f}–{mod_table['global_modifier'].max():.2f}×",
        fontsize=11,
    )
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig


def apply_calibration(val_df: pd.DataFrame, mod_table: pd.DataFrame) -> pd.DataFrame:
    """Add adjusted_predicted_min + adjusted_ratio columns using mod_table."""
    out = val_df.copy()
    out["global_modifier"] = [
        lookup_modifier(mod_table, s, d, t)["global_modifier"]
        for s, d, t in zip(out["season"], out["day_type"], out["time_bucket"])
    ]
    out["zone_premium"] = [
        lookup_modifier(mod_table, s, d, t)["zone_premium"] if in_tc else 1.0
        for s, d, t, in_tc in zip(
            out["season"], out["day_type"], out["time_bucket"], out["in_town_centre"]
        )
    ]
    out["adjusted_predicted_min"] = (
        out["predicted_travel_min"] * out["global_modifier"] * out["zone_premium"]
    )
    out["adjusted_ratio"] = out["actual_travel_min"] / out["adjusted_predicted_min"]
    return out


def postcalibration_residual_table(val_df_adj: pd.DataFrame, top_n: int = 5) -> pd.DataFrame:
    """Worst-residual segments after calibration, ranked by |median - 1|."""
    seg = (
        val_df_adj
        .groupby(["season", "day_type", "time_bucket"], observed=True)["adjusted_ratio"]
        .agg(n="size", median="median", mean="mean")
        .reset_index()
    )
    seg["abs_dev"] = (seg["median"] - 1.0).abs()
    return seg.sort_values("abs_dev", ascending=False).head(top_n).drop(columns="abs_dev").round(3)


def postcalibration_chart(val_df_adj: pd.DataFrame, save_path=None):
    """Before / after calibration histograms side-by-side."""
    raw_med = val_df_adj["ratio"].median()
    adj_med = val_df_adj["adjusted_ratio"].median()

    fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True)
    for ax, col, title, med in [
        (axes[0], "ratio", "Before calibration", raw_med),
        (axes[1], "adjusted_ratio", "After calibration", adj_med),
    ]:
        ax.hist(val_df_adj[col].clip(0.3, 3.0), bins=40, color="#7f7f7f",
                alpha=0.75, edgecolor="none")
        ax.axvline(1.0, color="black", linewidth=1.5, linestyle="--", label="ratio = 1.0")
        ax.axvline(med, color="#e8603c", linewidth=1.5, linestyle="-",
                   label=f"median = {med:.2f}")
        ax.set_xlabel("Ratio (actual / predicted)")
        ax.set_title(title)
        ax.legend()
        ax.grid(True, alpha=0.3)
    axes[0].set_ylabel("Incident count")
    plt.suptitle(
        f"Calibration residual — median {raw_med:.2f}× → {adj_med:.2f}× "
        f"after applying modifier table",
        fontsize=11,
    )
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig


def precalibration_kde(val_df: pd.DataFrame, save_path=None):
    """Actual vs *raw* (uncalibrated) modeled distribution KDE."""
    fig, ax = plt.subplots(figsize=(6, 5))
    clip = (0, 20)
    for col, label, color in [
        ("actual_travel_min", "Actual", "#e8603c"),
        ("predicted_travel_min", "Modeled (raw)", "steelblue"),
    ]:
        data = val_df[col].clip(*clip)
        xs = np.linspace(*clip, 300)
        kde = gaussian_kde(data, bw_method=0.15)
        ax.plot(xs, kde(xs), label=label, color=color, linewidth=2)
        ax.axvline(data.median(), color=color, linestyle="--", linewidth=1, alpha=0.7)
    ax.set_xlabel("Travel time (min)")
    ax.set_ylabel("Density")
    ax.set_title("Actual vs modeled distribution (pre-calibration)")
    ax.legend()
    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig


def postcalibration_kde(val_df_adj: pd.DataFrame, save_path=None):
    """Actual vs *adjusted* modeled distribution KDE."""
    fig, ax = plt.subplots(figsize=(6, 5))
    clip = (0, 20)
    for col, label, color in [
        ("actual_travel_min", "Actual", "#e8603c"),
        ("adjusted_predicted_min", "Modeled (adjusted)", "steelblue"),
    ]:
        data = val_df_adj[col].clip(*clip)
        xs = np.linspace(*clip, 300)
        kde = gaussian_kde(data, bw_method=0.15)
        ax.plot(xs, kde(xs), label=label, color=color, linewidth=2)
        ax.axvline(data.median(), color=color, linestyle="--", linewidth=1, alpha=0.7)
    ax.set_xlabel("Travel time (min)")
    ax.set_ylabel("Density")
    ax.set_title("Actual vs modeled distribution (post-calibration)")
    ax.legend()
    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig
