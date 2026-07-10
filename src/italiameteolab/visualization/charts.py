from __future__ import annotations

import logging

import plotly.express as px
import plotly.graph_objects as go

from ..config import Settings
from ..database import Database


def export_charts(settings: Settings, database: Database, logger: logging.Logger) -> dict[str, int]:
    """Esporta grafici HTML sempre; PNG/SVG/PDF se il backend opzionale Kaleido è presente."""
    output = settings.path("exports") / "charts"
    output.mkdir(parents=True, exist_ok=True)
    with database.connect(read_only=True) as connection:
        daily = connection.execute("""
            SELECT station_id, day, variable,
              CASE WHEN variable='precipitation' THEN sum_value ELSE mean_value END AS plot_value
            FROM daily_summary ORDER BY day
        """).fetchdf()
        events = connection.execute("SELECT station_id, level, count(*) AS event_count FROM detected_events GROUP BY station_id, level").fetchdf()
    daily = daily.rename(columns={"plot_value": "value"})
    if daily.empty: return {"charts": 0, "static_exports": 0}
    count = static = 0
    for station, group in daily.groupby("station_id"):
        group = group.copy()
        group["day"] = group["day"].astype("datetime64[us]")
        group["month"] = group["day"].dt.month
        group["year"] = group["day"].dt.year
        line = px.line(group, x="day", y="value", color="variable", facet_row="variable", title=f"Serie giornaliere — {station}")
        line.update_yaxes(matches=None)
        box = px.box(group, x="month", y="value", color="variable", points="all", title=f"Distribuzioni mensili — {station}")
        figures = [("serie", line), ("boxplot_mensile", box)]
        temperature = group[group["variable"] == "temperature_max"]
        if not temperature.empty:
            matrix = temperature.pivot_table(index="year", columns="month", values="value", aggfunc="mean")
            heatmap = px.imshow(matrix, aspect="auto", color_continuous_scale="RdYlBu_r", title=f"Heatmap temperatura massima — {station}", labels={"color": "°C"})
            figures.append(("heatmap_tmax", heatmap))
        for suffix, figure in figures:
            static += _write_figure(figure, output / f"{station}_{suffix}", logger)
            count += 1
    if not events.empty:
        ranking = px.bar(events, x="station_id", y="event_count", color="level", barmode="stack", title="Classifica nazionale degli eventi")
        static += _write_figure(ranking, output / "classifica_eventi", logger)
        count += 1
    return {"charts": count, "static_exports": static}


def _write_figure(figure: go.Figure, base: object, logger: logging.Logger) -> int:
    from pathlib import Path
    path = Path(base)
    figure.write_html(path.with_suffix(".html"), include_plotlyjs=True)
    written = 0
    try:
        for extension in ("png", "svg", "pdf"):
            figure.write_image(path.with_suffix(f".{extension}"))
            written += 1
    except (ValueError, ImportError, RuntimeError):
        logger.debug("Kaleido non disponibile: esportazione statica saltata per %s", path.name)
    return written
