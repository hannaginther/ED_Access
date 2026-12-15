"""Quick-look figures saved while a script runs, so each step can be checked by eye.

They go to results/steps/<script name>/ and never replace the report figures
(make_figures.py) or any table. Nothing here changes a calculation.

To also open each figure as soon as it is saved, run a script like this:
    SHOW_FIGURES=1 python scripts/build_network.py
"""

import os
from pathlib import Path
import webbrowser

import matplotlib
matplotlib.use("Agg")
import geopandas as gpd
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import MaxNLocator, StrMethodFormatter
import numpy as np
import pandas as pd
import shapely


FOLDER = Path("results/steps")
CRS = "EPSG:3400"          # Alberta 10-TM, metres: north is up. For drawing only; every
                           # calculation stays in the road network's own projection
ROAD_CRS = "EPSG:3347"     # the projection road geometries arrive in
OUTLINE = Path(__file__).resolve().parents[1] / "data/curated/alberta_outline.geojson"

# Fixed meaning throughout: BLUE main series, ORANGE second series / what to notice
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, MUTED, FAINT = "#191919", "#666666", "#d5d5d5"
BLUES = LinearSegmentedColormap.from_list("blues", ["#b6d5f8", "#519ced", "#1b64be", "#0e3d7e"])

# Used only while one of these figures is drawn, so report figures keep their own style
STYLE = {"font.size": 10, "text.color": INK, "axes.labelcolor": MUTED, "axes.edgecolor": FAINT,
         "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True,
         "xtick.color": MUTED, "ytick.color": MUTED, "grid.color": "#ebebeb",
         "legend.frameon": False, "figure.constrained_layout.use": True}


def heading(fig, title):
    """Title at the left edge of the whole figure, so long axis labels cannot push it off."""
    fig.suptitle(title, x=0.01, ha="left", fontsize=12, fontweight="bold")


def save(fig, script, name):
    """Save the figure, say where it is, and open it if SHOW_FIGURES=1."""
    path = FOLDER / script / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"           figure: {path}", flush=True)
    if os.environ.get("SHOW_FIGURES") == "1":
        webbrowser.open(path.resolve().as_uri())


def bars(script, name, labels, values, title, xlabel, fmt="{:,.0f}", mark=None, mark_label="",
         xlim=None):
    """Horizontal bars, first label on top, each with its value written beside it."""
    labels, values = [str(x) for x in labels], list(values)
    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(8, max(2.4, 0.34 * len(labels) + 1.3)))
        drawn = ax.barh(range(len(labels)), values, height=0.65, color=BLUE)
        ax.bar_label(drawn, [fmt.format(v) for v in values], padding=4, color=INK, fontsize=9,
                     zorder=4, bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.8})
        if mark is not None:
            ax.axvline(mark, color=ORANGE, lw=2)
            ax.text(mark, 1.0, f"{mark_label} ", color=INK, fontsize=9, ha="right", va="bottom",
                    transform=ax.get_xaxis_transform())
        ax.set_yticks(range(len(labels)), labels)
        ax.invert_yaxis()
        ax.margins(x=0.12)
        if xlim:
            ax.set_xlim(*xlim)
        heading(fig, title)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
        ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.set_xlabel(xlabel)
        ax.grid(axis="x")
        save(fig, script, name)


def monthly(script, name, table, title, ylabel, shade=None, shade_label=""):
    """Stacked bars, one per month. `table`: index = month start, one column per series."""
    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(9, 3.8))
        x, bottom = np.arange(len(table)), np.zeros(len(table))
        for column, colour in zip(table.columns, [BLUE, ORANGE, AQUA]):
            ax.bar(x, table[column], bottom=bottom, width=0.8, color=colour, label=column,
                   edgecolor="white", linewidth=0.6)
            bottom += table[column].to_numpy()
        if shade:
            inside = np.flatnonzero((table.index >= shade[0]) & (table.index <= shade[1]))
            if len(inside):
                ax.axvspan(inside[0] - 0.5, inside[-1] + 0.5, color="#f0f0f0", zorder=0)
                ax.text(inside.mean(), 1.0, shade_label, ha="center", va="bottom", fontsize=9,
                        color=MUTED, transform=ax.get_xaxis_transform())
        every = max(1, len(table) // 12)
        ax.set_xticks(x[::every], [f"{d:%b}\n{d:%Y}" for d in table.index[::every]], fontsize=8)
        heading(fig, title)
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.set_ylabel(ylabel)
        ax.grid(axis="y")
        if len(table.columns) > 1:
            ax.legend(loc="center left", bbox_to_anchor=(1, 0.5))
        save(fig, script, name)


def line(script, name, x, y, title, xlabel, ylabel, step=False, notes=()):
    """One line. `notes` are (x, y, text) points to mark on it."""
    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(9, 3.8))
        ax.plot(x, y, color=BLUE, lw=1.2 if step else 2, drawstyle="steps-post" if step else "default")
        for a, b, text in notes:
            ax.plot([a], [b], "o", ms=8, color=BLUE, mec="white", mew=1.5)
            ax.annotate(text, (a, b), xytext=(9, -13), textcoords="offset points", fontsize=9)
        heading(fig, title)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_ylim(bottom=0)
        ax.grid(axis="y")
        save(fig, script, name)


def points(df):
    """Map positions (metres) of a table with latitude and longitude columns."""
    return gpd.GeoDataFrame(df.reset_index(drop=True), geometry=gpd.points_from_xy(
        pd.to_numeric(df["longitude"]), pd.to_numeric(df["latitude"])), crs="EPSG:4326").to_crs(CRS)


def draw_outline(ax, scale=1):
    """A faint Alberta border behind a map. `scale` is metres per map unit."""
    border = gpd.read_file(OUTLINE).to_crs(CRS).geometry.iloc[0].exterior
    x, y = np.asarray(border.coords).T / scale
    ax.plot(x, y, color="#dadada", lw=0.7, zorder=0.5)


def map_figure(script, name, title, layers=(), roads=None, note=""):
    """A map of point layers over optional roads.

    layers: dicts with df (latitude / longitude columns), label, and either color or
            values + values_label (shaded light to dark); optional size and marker
    roads:  list of (line geometries in ROAD_CRS, color, width, label)
    """
    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(7, 8.2))
        draw_outline(ax)
        for geometry, colour, width, label in roads or []:
            parts = shapely.get_parts(gpd.GeoSeries(geometry, crs=ROAD_CRS).to_crs(CRS).to_numpy())
            ax.add_collection(LineCollection([shapely.get_coordinates(g) for g in parts],
                                             colors=colour, linewidths=width, rasterized=True))
            ax.plot([], [], color=colour, lw=max(width, 1.5), label=label)
        for layer in layers:
            at = points(layer["df"]).geometry
            style = {"s": layer.get("size", 8), "marker": layer.get("marker", "o"), "zorder": 3}
            if style["marker"] != "+":
                style["linewidths"] = 0
            if "values" in layer:
                values = np.asarray(layer["values"], dtype=float)
                order = np.argsort(values)                        # largest values drawn on top
                drawn = ax.scatter(at.x.to_numpy()[order], at.y.to_numpy()[order], c=values[order],
                                   cmap=BLUES, vmax=layer.get("vmax"), **style)
                fig.colorbar(drawn, ax=ax, shrink=0.45, label=layer["values_label"],
                             extend="max" if layer.get("vmax") else "neither")
            else:
                ax.scatter(at.x, at.y, color=layer["color"], label=layer["label"], **style)
        ax.autoscale_view()
        ax.set_aspect("equal")
        ax.axis("off")
        heading(fig, title)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="upper left", bbox_to_anchor=(0, 0), ncols=2, markerscale=1.6)
        if note:
            fig.supxlabel(note, fontsize=9, color=MUTED)
        save(fig, script, name)
