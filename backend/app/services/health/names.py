"""Plain-English names for the health indicators (for the API and the DTC context)."""

NAMES: dict[str, str] = {
    "batt_rest_v": "Battery voltage at rest",
    "batt_crank_min_v": "Battery voltage while starting",
    "charging_v_idle": "Charging voltage at idle",
    "warmup_s": "Engine warm-up time",
    "coolant_10min_c": "Coolant temperature 10 minutes after a cold start",
    "coolant_idle_peak_c": "Hottest coolant temperature at idle",
    "overheat_s": "Time overheating",
    "trim_idle_b1": "Fuel trim at idle (bank 1)",
    "trim_idle_b2": "Fuel trim at idle (bank 2)",
    "trim_cruise_b1": "Fuel trim at steady speed (bank 1)",
    "trim_cruise_b2": "Fuel trim at steady speed (bank 2)",
    "ltft_b1": "Long-term fuel trim (bank 1)",
    "maf_idle_norm": "Airflow at idle",
    "maf_vs_map": "Airflow sensor vs manifold pressure",
    "idle_rpm_std": "Idle smoothness (RPM wobble)",
    "km_since_clear": "Distance since fault codes were cleared",
    "high_rpm_share": "Share of time at high RPM",
    "m06_o2_b1s1": "O2 sensor self-test margin (bank 1)",
    "m06_o2_b2s1": "O2 sensor self-test margin (bank 2)",
    "m06_cat_b1": "Catalyst self-test margin (bank 1)",
    "m06_cat_b2": "Catalyst self-test margin (bank 2)",
    "m06_misfire": "Misfire self-test margin (worst cylinder)",
}

LEVEL_WORDS = {"normal": "Normal", "watch": "Watch", "service_soon": "Service soon"}


def name(indicator: str) -> str:
    return NAMES.get(indicator, indicator)
