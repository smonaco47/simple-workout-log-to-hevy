"""
SQLite → Transform Pipeline → CSV
Usage: python sqlite_to_csv.py path/to/database.db output.csv
"""

import csv
import datetime
import sqlite3
from enum import StrEnum
from functools import partial
from typing import Any

import click


class WeightUnit(StrEnum):
    Lbs = "lbs"
    Kg = "kg"


# ---------------------------------------------------------------------------
# 1. CONNECTION & PRIMARY QUERY
# ---------------------------------------------------------------------------

QUERY = """
    SELECT
        date,
        time,
        exercise as exercise_name,
        comment as note,
        weight as weight_lbs,
        rep,
        reps.id as overall_rep_id
    FROM workouts
    JOIN reps on reps.date_id = workouts.id
    ORDER BY overall_rep_id
"""


def fetch_data(db_path: str, query: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Run query and return (rows as list-of-dicts, column names)."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # lets us access columns by name

    try:
        cursor = conn.execute(query)
        rows = [dict(row) for row in cursor.fetchall()]
        columns = [desc[0] for desc in cursor.description]
        print(f"✓ Fetched {len(rows)} rows, {len(columns)} columns")
        return rows, columns
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. TRANSFORMATION FUNCTIONS
# ---------------------------------------------------------------------------

# --- 2a. String swap maps (extend these as needed) -------------------------


def load_swap_map(csv_path: str) -> dict[str, str]:
    """
    Read a two-column CSV (original, target) and return a lookup dict.
    Keys are lowercased so matching is case-insensitive at transform time.
    Raises FileNotFoundError if the file is missing, ValueError if the
    expected columns are absent.
    """
    mapping: dict[str, str] = {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or not {"original", "target"}.issubset(
            reader.fieldnames
        ):
            raise ValueError(
                f"{csv_path} must have 'original' and 'target' columns; "
                f"got {reader.fieldnames}"
            )
        for row in reader:
            key = row["original"].strip().lower()
            mapping[key] = row["target"].strip()
    print(f"  ✓ Loaded {len(mapping)} entries from {csv_path}")
    return mapping


def make_string_swap(
    column: str,
    mapping: dict[str, str],
    rows: list[dict[str, Any]],
    default_passthrough: bool = True,
) -> list[dict[str, Any]]:
    """
    Factory: returns a transform that replaces values in `column` using `mapping`.
    If default_passthrough is True, unmapped values are left unchanged.
    """

    for row in rows:
        if column in row:
            original = (
                str(row[column]).strip().lower() if row[column] is not None else ""
            )
            row[column] = (
                mapping.get(original)
                or mapping.get(str(row[column]).strip())
                or (row[column] if default_passthrough else "Unknown")
            )
    return rows


def set_first_timestamp_per_workout(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Set the timestamp to be the same for whole workout."""
    previous_date = None
    timestamp = None
    for row in rows:
        if row["date"] != previous_date:
            previous_date = row["date"]
            d = datetime.datetime.strptime(row["date"].strip(), "%Y-%m-%d").date()
            t = datetime.datetime.strptime(row["time"], "%H:%M").time()
            timestamp = datetime.datetime.combine(d, t).strftime("%Y-%m-%d %H:%M:%S")

        row["timestamp"] = timestamp
    return rows


def convert_lbs_to_kg(
    source_column: str, target_column: str, rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Convert weight_lbs (float) → weight_kg, drop the original column."""
    LBS_PER_KG = 2.20462
    for row in rows:
        raw = row[source_column]
        try:
            row[target_column] = (
                round(float(raw) / LBS_PER_KG, 3) if raw is not None else None
            )
        except (ValueError, TypeError):
            row[target_column] = None
    return rows


def strip_whitespace(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trim leading/trailing whitespace from all string fields."""
    for row in rows:
        for key, val in row.items():
            if isinstance(val, str):
                row[key] = val.strip()
    return rows


def normalize_nulls(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace None with empty string for clean CSV output."""
    for row in rows:
        for key, val in row.items():
            if val is None:
                row[key] = ""
    return rows


def convert_row_id_to_rep_number(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert global rep id to a per-exercise per-workout ordering."""
    previous_date_workout = (None, None)
    counter = 0
    for row in rows:
        if (row["exercise_name"], row["date"]) != previous_date_workout:
            previous_date_workout = (row["exercise_name"], row["date"])
            counter = 1
        else:
            counter += 1

        row["rep_id"] = counter
    return rows


OUTPUT_COLUMNS = [
    "Date",
    "Workout Name",
    "Duration",
    "Exercise Name",
    "Set Order",
    "Weight",
    "Reps",
    "Distance",
    "Seconds",
    "Notes",
    "Workout Notes",
    "RPE",
]


def shape_to_output(
    weight_unit: WeightUnit, rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    shaped = []
    for row in rows:
        shaped.append(
            {
                "Date": row["timestamp"],
                "Workout Name": "Backfilled",
                "Duration": "1m",
                "Exercise Name": row["exercise_name"],
                "Set Order": row["rep_id"],
                "Weight": row[
                    "weight_lbs" if weight_unit == WeightUnit.Lbs else "weight_kg"
                ],
                "Reps": row["rep"],
                "Distance": 0,
                "Seconds": 0,
                "Notes": row["note"],
                "Workout Notes": "",
                "RPE": "",
            }
        )
    return shaped


# ---------------------------------------------------------------------------
# 3. PIPELINE DEFINITION
# ---------------------------------------------------------------------------


def run_pipeline(
    rows: list[dict[str, Any]], exercise_name_csv: str, weight_unit: WeightUnit
) -> list[dict[str, Any]]:
    """Apply every transform in sequence."""
    exercise_name_map = load_swap_map(exercise_name_csv)

    for transform in [
        strip_whitespace,
        partial(make_string_swap, "exercise_name", exercise_name_map),
        partial(
            convert_lbs_to_kg, source_column="weight_lbs", target_column="weight_kg"
        ),
        convert_row_id_to_rep_number,
        set_first_timestamp_per_workout,
        normalize_nulls,
        partial(shape_to_output, weight_unit),
    ]:
        rows = transform(rows=rows)  # type: ignore
    return rows


# ---------------------------------------------------------------------------
# 4. WRITE CSV
# ---------------------------------------------------------------------------


def write_csv(
    rows: list[dict[str, Any]],
    path: str,
    out_columns: list[str] | None = OUTPUT_COLUMNS,
) -> None:
    if not rows:
        print("No rows to write.")
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        if not out_columns:
            out_columns = list(rows[0].keys())
        writer = csv.DictWriter(f, fieldnames=out_columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"✓ Written {len(rows)} rows to {path}")


# ---------------------------------------------------------------------------
# 5. CLI
# ---------------------------------------------------------------------------


def convert_sqlite_to_csv(
    db_path: str, output_csv: str, name_map: str, weight_unit: WeightUnit
) -> None:
    print(f"Step 1: Fetching data from {db_path} …")
    rows, _columns = fetch_data(db_path, QUERY)

    print("\nStep 2 & 3: Running pipeline …")
    rows = run_pipeline(rows, name_map, weight_unit)

    print("\nStep 4: Writing CSV …")
    write_csv(rows, output_csv)

    print("\nDone.")


@click.group()
def cli() -> None:
    pass


@cli.command()
@click.argument("database_path")
@click.option("--out", default="out.csv", help="Path to write the output CSV")
@click.option(
    "--name_map",
    default="name_map.csv",
    help="Path to file with name mappings, columns: original,target",
)
@click.option(
    "--weight_unit",
    type=WeightUnit,
    default="kg",
    help="What weight unit to use (lbs or kg) -- I found kg works better",
)
def convert_to_csv(
    database_path: str, out: str, name_map: str, weight_unit: WeightUnit
) -> None:
    convert_sqlite_to_csv(database_path, out, name_map, weight_unit)


@cli.command()
@click.argument("database_path")
@click.option("--out", default="names.csv", help="Path to write the output CSV")
def extract_exercise_names_from_sql_lite(database_path: str, out: str) -> None:
    name_query = """
            SELECT
                exercise as exercise_name,
                count(*)
            FROM workouts
            JOIN reps on reps.date_id = workouts.id
            GROUP BY exercise_name
            HAVING count(*) > 0
        """
    rows, _columns = fetch_data(database_path, name_query)
    write_csv(rows, out, None)


if __name__ == "__main__":
    cli()
