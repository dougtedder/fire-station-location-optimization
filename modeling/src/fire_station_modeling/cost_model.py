import numpy as np
import pandas as pd


def annual_facility_savings(closed_station_keys: list[str], budgets_df: pd.DataFrame) -> float:
    """Sum of annual facility operating costs for stations being closed."""
    mask = budgets_df["station_key"].isin(closed_station_keys) & budgets_df["total_annual_budget"].notna()
    return float(budgets_df.loc[mask, "total_annual_budget"].sum())


def estimate_new_station_opex(budgets_df: pd.DataFrame) -> float:
    """Estimate annual operating cost for a new station.

    Uses the mean of existing non-Central satellite station budgets as a proxy.
    Replace with a direct estimate when construction specs are available.
    """
    exclude = ["D-2 - Station 2"]
    mask = ~budgets_df["station_key"].isin(exclude) & budgets_df["total_annual_budget"].notna()
    return float(budgets_df.loc[mask, "total_annual_budget"].mean())


def npv_annuity(annual_cashflow: float, discount_rate: float, years: int) -> float:
    """Present value of a constant annual cashflow."""
    t = np.arange(1, years + 1)
    return float(np.sum(annual_cashflow / (1 + discount_rate) ** t))


def scenario_npv(
    closed_station_keys: list[str],
    new_station_count: int,
    budgets_df: pd.DataFrame,
    config: dict,
    construction_cost_per_station: float | None = None,
    land_cost_per_station: float | None = None,
    property_value_per_closed_station: float = 0.0,
) -> dict:
    """Calculate NPV for a station reduction scenario.

    Args:
        closed_station_keys: station keys being eliminated.
        new_station_count: number of new stations being built.
        budgets_df: station_budgets DataFrame.
        config: scenario config dict (uses npv_discount_rate, npv_horizons_years).
        construction_cost_per_station: new station construction cost. None = TBD placeholder.
        land_cost_per_station: land acquisition cost per new station. None = TBD placeholder.
        property_value_per_closed_station: estimated market value per closed station property.

    Returns:
        Dict with annual cashflows, upfront costs, NPV at each horizon, and payback period.
    """
    annual_savings = annual_facility_savings(closed_station_keys, budgets_df)
    new_opex = estimate_new_station_opex(budgets_df) * new_station_count
    net_annual = annual_savings - new_opex

    capex = (construction_cost_per_station or 0) + (land_cost_per_station or 0)
    net_upfront = capex * new_station_count - property_value_per_closed_station * len(closed_station_keys)

    rate = config["npv_discount_rate"]
    result = {
        "annual_facility_savings": annual_savings,
        "new_station_annual_opex": new_opex,
        "net_annual_cashflow": net_annual,
        "net_upfront_cost": net_upfront,
        "construction_cost_assumed": construction_cost_per_station,
        "land_cost_assumed": land_cost_per_station,
        "property_offset_assumed": property_value_per_closed_station * len(closed_station_keys),
    }

    for years in config["npv_horizons_years"]:
        pv = npv_annuity(net_annual, rate, years)
        result[f"npv_{years}yr"] = pv - net_upfront
        result["payback_years"] = (net_upfront / net_annual) if net_annual > 0 else float("inf")

    if construction_cost_per_station is None or land_cost_per_station is None:
        result["note"] = "Construction/land costs not yet estimated — NPV excludes capital costs"

    return result


def sensitivity_table(
    closed_station_keys: list[str],
    new_station_count: int,
    budgets_df: pd.DataFrame,
    config: dict,
    construction_costs: list[float],
    land_costs: list[float],
    horizon_years: int = 20,
) -> pd.DataFrame:
    """Build a sensitivity table varying construction and land costs.

    Returns a DataFrame indexed by construction cost with land cost as columns,
    showing NPV at the given horizon.
    """
    rows = []
    for cc in construction_costs:
        row = {"construction_cost": cc}
        for lc in land_costs:
            npv_result = scenario_npv(
                closed_station_keys, new_station_count, budgets_df, config,
                construction_cost_per_station=cc, land_cost_per_station=lc,
            )
            row[f"land_{lc:,.0f}"] = npv_result.get(f"npv_{horizon_years}yr", None)
        rows.append(row)
    return pd.DataFrame(rows).set_index("construction_cost")
