"""Small helpers so every pipeline script prints its summary the same way.

    title("build_origins", "one trip origin per populated Alberta DA")
    section("Inputs")
    line("data/raw/census/2021_92-151_X.csv", "68,167 Alberta blocks")
    table(df, left=["name"])

While a script is still working, these say what it is doing:

    start("build_origins", "one trip origin per populated Alberta DA")
    step("Reading the census blocks")
    progress(20, 102, "EDs")
"""

import time

import pandas as pd


LABEL_WIDTH = 28
MAX_CELL = 45      # longer text in a table cell is cut and ends with "..."


STARTED = time.perf_counter()


def start(script, purpose):
    """Printed before any work is done: which script this is and what it makes."""
    print(f"\n=== {script} ===\n{purpose}\n", flush=True)


def step(message):
    """One progress line, with the seconds since the script started."""
    print(f"[{time.perf_counter() - STARTED:6.1f} s] {message}", flush=True)


def progress(done, total, what, every=1):
    """A counter inside a long loop: printed every `every` items and at the end."""
    if done % every == 0 or done == total:
        print(f"           {done:,} of {total:,} {what}", flush=True)


def title(script, purpose):
    """First line of the summary: which step ran and what it makes."""
    print(f"\n{script}: {purpose}")


def section(heading):
    print(f"\n{heading}")


def line(label, value="", note=""):
    """One indented 'label  value  (note)' line. Numbers get thousands separators."""
    if isinstance(value, int):
        value = f"{value:,}"
    text = f"  {label:<{LABEL_WIDTH}} {value:>9}" if value != "" else f"  {label}"
    if note:
        text += f"  ({note})"
    print(text.rstrip())


def table(df, left=()):
    """Print a small table, indented. `left` columns are left-aligned; long text is cut."""
    df = df.copy()
    for col in df.columns:
        if not pd.api.types.is_numeric_dtype(df[col]):
            df[col] = df[col].astype(str).str.replace("\n", " ").map(
                lambda s: s if len(s) <= MAX_CELL else s[:MAX_CELL - 3] + "...")
    for col in left:
        width = max(df[col].str.len().max(), len(col))
        df[col] = df[col].str.ljust(width)
        df = df.rename(columns={col: col.ljust(width)})
    for row in df.to_string(index=False).splitlines():
        print(("  " + row).rstrip())


def head(path, df, columns=None, left=()):
    """Say where the table was written and show its first 5 rows."""
    print(f"\nWrote {path}  ({len(df):,} rows). First 5 rows:")
    table(df[columns or list(df.columns)].head(), left=left)
