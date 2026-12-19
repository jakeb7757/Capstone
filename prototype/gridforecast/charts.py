"""Server-rendered Matplotlib PNG charts for GridForecast study reliability (ADR-0057)."""

import io
import math

from gridforecast.models.analysis import TEMP_REGIMES

_MPL_CLASSES = None


def _matplotlib_classes():
    """Import Matplotlib Agg backend lazily so startup avoids eager import overhead."""
    global _MPL_CLASSES
    if _MPL_CLASSES is None:
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        _MPL_CLASSES = (Figure, FigureCanvasAgg)
    return _MPL_CLASSES


ALLOWED_CHARTS = ("monthly_error", "diurnal_profile", "temp_regime")

AUTHORITY_COLORS = {
    "SWPP": "#086c68",
    "MISO": "#1f5a99",
    "ERCO": "#b85d19",
}

AUTHORITY_MARKERS = {
    "SWPP": "o",
    "MISO": "s",
    "ERCO": "^",
}

TEMP_REGIME_LABELS = {
    "freezing": "Freezing\n(<0 °C)",
    "cool": "Cool\n(0–<10 °C)",
    "mild": "Mild\n(10–<18 °C)",
    "warm": "Warm\n(18–<28 °C)",
    "hot": "Hot\n(>=28 °C)",
    "missing": "Missing\nproxy",
}


def _fraction_to_float(fraction):
    if fraction is None:
        return None
    return fraction["numerator"] / fraction["denominator"]


def _filter_subtitle(filters):
    mode_label = (
        "Cross-authority UTC common hours"
        if filters.get("sample_mode") == "common"
        else "Available paired hours"
    )
    dq = filters.get("demand_quality", "clean")
    dq_label = {
        "clean": "Clean demand (anomalies excluded)",
        "all": "All demand (raw, anomalies included)",
        "flagged": "Flagged demand anomalies only",
    }.get(dq, dq)
    parts = [mode_label, dq_label]
    parts.append("Authorities: All" if filters.get("authority", "all") == "all" else f"Authority: {filters['authority']}")
    if filters.get("month"):
        parts.append(f"Month: {filters['month']}")
    if filters.get("date_from") or filters.get("date_to"):
        parts.append(f"UTC dates: {filters.get('date_from') or '2025-01-01'}..{filters.get('date_to') or '2025-12-31'}")
    if filters.get("season"):
        parts.append(f"Season: {filters['season'].capitalize()}")
    if filters.get("local_hour") is not None:
        parts.append(f"Local hour: {filters['local_hour']:02d}:00")
    if filters.get("temp_regime"):
        parts.append(f"Temp regime: {filters['temp_regime']}")
    return " · ".join(parts)


def _render_figure_png(fig):
    _, FigureCanvasAgg = _matplotlib_classes()
    buf = io.BytesIO()
    try:
        canvas = FigureCanvasAgg(fig)
        canvas.print_png(buf)
        return buf.getvalue()
    finally:
        fig.clear()


def _render_empty_chart(title, subtitle, footnote):
    Figure, _ = _matplotlib_classes()
    fig = Figure(figsize=(9.0, 4.4), dpi=150)
    ax = fig.add_subplot(1, 1, 1)
    ax.axis("off")
    ax.text(0.5, 0.72, title, ha="center", va="center", fontsize=13, fontweight="bold", color="#183343")
    ax.text(0.5, 0.56, subtitle, ha="center", va="center", fontsize=9.5, color="#485e6b")
    ax.text(
        0.5,
        0.36,
        "No eligible paired observations match the selected filters.",
        ha="center",
        va="center",
        fontsize=11,
        color="#183343",
        bbox={"boxstyle": "round,pad=0.6", "facecolor": "#f3f6f7", "edgecolor": "#ccd8de"},
    )
    ax.text(0.5, 0.12, footnote, ha="center", va="center", fontsize=8.2, color="#485e6b", wrap=True)
    return _render_figure_png(fig)


def _has_observations(breakdown, authorities):
    for buckets in breakdown.values():
        for code in authorities:
            pair = buckets.get(code, {}).get("paired")
            if pair and pair.get("count", 0) > 0:
                return True
    return False


def _style_axis(ax, ylabel):
    ax.set_ylabel(ylabel, fontsize=9.5, color="#183343")
    ax.grid(axis="y", linestyle=":", alpha=0.6, color="#ccd8de")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(colors="#183343", labelsize=8.5)


def _plot_monthly_error(payload):
    filters = payload["filters"]
    authorities = payload["compared_authorities"]
    by_month = payload["active_breakdowns"]["by_month"]
    title = "Monthly Forecast Reliability (Archived DF vs. Actual D)"
    subtitle = _filter_subtitle(filters)
    footnote = "Source: Archived EIA-930 D & DF (positive bias = DF > D). Retrospective snapshot; failed ADR-0009 gates retained."

    if not by_month or not _has_observations(by_month, authorities):
        return _render_empty_chart(title, subtitle, footnote)

    months = list(by_month.keys())
    x_positions = list(range(len(months)))

    Figure, _ = _matplotlib_classes()
    fig = Figure(figsize=(9.2, 5.4), dpi=150)
    ax_mae = fig.add_subplot(2, 1, 1)
    ax_bias = fig.add_subplot(2, 1, 2, sharex=ax_mae)

    for code in authorities:
        color = AUTHORITY_COLORS.get(code, "#183343")
        marker = AUTHORITY_MARKERS.get(code, "o")
        mae_vals = []
        bias_vals = []
        for month in months:
            paired = by_month[month].get(code, {}).get("paired", {})
            mae = _fraction_to_float(paired.get("mae_mw")) if paired.get("count") else None
            bias = _fraction_to_float(paired.get("bias_mw")) if paired.get("count") else None
            mae_vals.append(math.nan if mae is None else mae)
            bias_vals.append(math.nan if bias is None else bias)

        ax_mae.plot(x_positions, mae_vals, marker=marker, linewidth=2.0, markersize=5, label=code, color=color)
        ax_bias.plot(x_positions, bias_vals, marker=marker, linewidth=2.0, markersize=5, label=code, color=color)

    ax_mae.set_title(f"{title}\n{subtitle}", fontsize=10.5, color="#183343", pad=10)
    _style_axis(ax_mae, "MAE (MW)")
    ax_mae.set_ylim(bottom=0)
    ax_mae.legend(loc="upper right", frameon=True, fontsize=8.5)
    ax_mae.tick_params(labelbottom=False)

    ax_bias.axhline(0, color="#485e6b", linestyle="--", linewidth=1.0)
    _style_axis(ax_bias, "Signed bias (MW)")
    ax_bias.set_xticks(x_positions)
    ax_bias.set_xticklabels(months, rotation=25 if len(months) > 6 else 0, ha="right" if len(months) > 6 else "center")
    ax_bias.set_xlabel("UTC month", fontsize=9.5, color="#183343")

    fig.text(0.5, 0.015, footnote, ha="center", va="bottom", fontsize=7.8, color="#485e6b")
    fig.tight_layout(rect=(0.0, 0.04, 1.0, 1.0))
    return _render_figure_png(fig)


def _plot_diurnal_profile(payload):
    filters = payload["filters"]
    authorities = payload["compared_authorities"]
    by_hour = payload["active_breakdowns"]["by_local_hour"]
    title = "Diurnal Error Profile by Authority Local Operating Hour"
    subtitle = _filter_subtitle(filters)
    footnote = "Local hours reflect America/Chicago DST (SWPP/ERCO) and fixed UTC-05:00 (MISO). Unobserved hours stay gapped."

    if not by_hour or not _has_observations(by_hour, authorities):
        return _render_empty_chart(title, subtitle, footnote)

    hours = list(range(24))
    Figure, _ = _matplotlib_classes()
    fig = Figure(figsize=(9.2, 5.4), dpi=150)
    ax_mae = fig.add_subplot(2, 1, 1)
    ax_bias = fig.add_subplot(2, 1, 2, sharex=ax_mae)

    for code in authorities:
        color = AUTHORITY_COLORS.get(code, "#183343")
        marker = AUTHORITY_MARKERS.get(code, "o")
        mae_vals = []
        bias_vals = []
        for hour in hours:
            paired = by_hour.get(str(hour), {}).get(code, {}).get("paired", {})
            mae = _fraction_to_float(paired.get("mae_mw")) if paired.get("count") else None
            bias = _fraction_to_float(paired.get("bias_mw")) if paired.get("count") else None
            mae_vals.append(math.nan if mae is None else mae)
            bias_vals.append(math.nan if bias is None else bias)

        ax_mae.plot(hours, mae_vals, marker=marker, linewidth=2.0, markersize=4.5, label=code, color=color)
        ax_bias.plot(hours, bias_vals, marker=marker, linewidth=2.0, markersize=4.5, label=code, color=color)

    ax_mae.set_title(f"{title}\n{subtitle}", fontsize=10.5, color="#183343", pad=10)
    _style_axis(ax_mae, "MAE (MW)")
    ax_mae.set_ylim(bottom=0)
    ax_mae.legend(loc="upper right", frameon=True, fontsize=8.5)
    ax_mae.tick_params(labelbottom=False)

    ax_bias.axhline(0, color="#485e6b", linestyle="--", linewidth=1.0)
    _style_axis(ax_bias, "Signed bias (MW)")
    ax_bias.set_xticks(hours)
    ax_bias.set_xticklabels([f"{h:02d}" for h in hours])
    ax_bias.set_xlabel("Authority local operating hour (00–23)", fontsize=9.5, color="#183343")

    fig.text(0.5, 0.015, footnote, ha="center", va="bottom", fontsize=7.8, color="#485e6b")
    fig.tight_layout(rect=(0.0, 0.04, 1.0, 1.0))
    return _render_figure_png(fig)


def _plot_temp_regime(payload):
    filters = payload["filters"]
    authorities = payload["compared_authorities"]
    by_regime = payload["active_breakdowns"]["by_temp_regime"]
    title = "Error by Observed NOAA Airport Proxy Temperature Regime"
    subtitle = _filter_subtitle(filters)
    footnote = "Observed airport proxy averages anchored at 0 °C & 18 °C (ADR-0004), not BA-wide weather or weather forecasts."

    if not by_regime or not _has_observations(by_regime, authorities):
        return _render_empty_chart(title, subtitle, footnote)

    regimes = [r for r in TEMP_REGIMES if r in by_regime]
    Figure, _ = _matplotlib_classes()
    fig = Figure(figsize=(9.2, 5.6), dpi=150)
    ax_mae = fig.add_subplot(2, 1, 1)
    ax_bias = fig.add_subplot(2, 1, 2, sharex=ax_mae)

    n_auth = max(len(authorities), 1)
    bar_width = min(0.25, 0.72 / n_auth)
    base_positions = list(range(len(regimes)))

    max_mae = 0.0
    for idx, code in enumerate(authorities):
        color = AUTHORITY_COLORS.get(code, "#183343")
        offset = (idx - (n_auth - 1) / 2.0) * bar_width
        xs = [x + offset for x in base_positions]
        maes = []
        biases = []
        counts = []
        for regime in regimes:
            paired = by_regime[regime].get(code, {}).get("paired", {})
            cnt = paired.get("count", 0)
            counts.append(cnt)
            mae = _fraction_to_float(paired.get("mae_mw")) if cnt else 0.0
            bias = _fraction_to_float(paired.get("bias_mw")) if cnt else 0.0
            maes.append(mae)
            biases.append(bias)
            if mae > max_mae:
                max_mae = mae

        bars = ax_mae.bar(xs, maes, width=bar_width * 0.92, label=code, color=color, alpha=0.92)
        ax_bias.bar(xs, biases, width=bar_width * 0.92, label=code, color=color, alpha=0.92)
        for bar, cnt in zip(bars, counts, strict=True):
            if cnt > 0:
                ax_mae.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    bar.get_height(),
                    f"n={cnt}",
                    ha="center",
                    va="bottom",
                    fontsize=6.8,
                    color="#183343",
                    rotation=0 if n_auth == 1 else 25,
                )

    ax_mae.set_title(f"{title}\n{subtitle}", fontsize=10.5, color="#183343", pad=10)
    _style_axis(ax_mae, "MAE (MW)")
    if max_mae > 0:
        ax_mae.set_ylim(0, max_mae * 1.18)
    else:
        ax_mae.set_ylim(bottom=0)
    ax_mae.legend(loc="upper right", frameon=True, fontsize=8.5)
    ax_mae.tick_params(labelbottom=False)

    ax_bias.axhline(0, color="#485e6b", linestyle="--", linewidth=1.0)
    _style_axis(ax_bias, "Signed bias (MW)")
    ax_bias.set_xticks(base_positions)
    ax_bias.set_xticklabels([TEMP_REGIME_LABELS.get(r, r) for r in regimes])

    fig.text(0.5, 0.015, footnote, ha="center", va="bottom", fontsize=7.8, color="#485e6b")
    fig.tight_layout(rect=(0.0, 0.04, 1.0, 1.0))
    return _render_figure_png(fig)


CHART_BUILDERS = {
    "monthly_error": _plot_monthly_error,
    "diurnal_profile": _plot_diurnal_profile,
    "temp_regime": _plot_temp_regime,
}


def render_reliability_chart(chart_name, payload):
    """Render an allow-listed reliability chart as PNG bytes using headless Agg."""
    builder = CHART_BUILDERS.get(chart_name)
    if builder is None:
        raise ValueError(f"Unsupported chart name: {chart_name!r}")
    return builder(payload)
