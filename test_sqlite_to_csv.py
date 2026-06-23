# mypy: disable-error-code=no-untyped-def

"""
Tests for sqlite_to_csv.py transformations and CSV writing.
Run with: pytest test_sqlite_to_csv.py -v
"""

import csv
from pathlib import Path
from typing import Any

import pytest

from sqlite_to_csv import (
    OUTPUT_COLUMNS,
    WeightUnit,
    convert_lbs_to_kg,
    convert_row_id_to_rep_number,
    load_swap_map,
    make_string_swap,
    normalize_nulls,
    set_first_timestamp_per_workout,
    shape_to_output,
    strip_whitespace,
    write_csv,
)


def make_row(**kwargs) -> dict[str, Any]:
    """Return a minimal row dict; callers supply only the fields they care about."""
    defaults = {
        "date": "2024-01-01",
        "time": "08:00",
        "exercise_name": "Squat",
        "note": "",
        "weight_lbs": 100.0,
        "weight_kg": None,
        "rep": 5,
        "overall_rep_id": 1,
    }
    return {**defaults, **kwargs}


@pytest.mark.parametrize(
    "value, expected",
    [
        ("  hello  ", "hello"),
        ("\ttabs\t", "tabs"),
        ("clean", "clean"),
        ("", ""),
        (1, 1),
        (None, None),
    ],
)
def test_strip_whitespace_strings(value, expected) -> None:
    rows = [{"foo": value, "bar": 5, "foobar": "  "}]
    result = strip_whitespace(rows=rows)
    assert result[0]["foo"] == expected
    assert result[0]["bar"] == 5
    assert result[0]["foobar"] == ""


@pytest.mark.parametrize("value", [None, 0, "", "text", 3.14])
def test_normalize_nulls(value) -> None:
    rows = [{"field": value}]
    result = normalize_nulls(rows=rows)
    expected = "" if value is None else value
    assert result[0]["field"] == expected


def test_load_swap_map_basic(tmp_path: Path) -> None:
    p = tmp_path / "map.csv"
    p.write_text("original,target\nSquat,Back Squat\nDL,Deadlift\n")
    mapping = load_swap_map(str(p))
    assert mapping == {"squat": "Back Squat", "dl": "Deadlift"}


def test_load_swap_map_missing_columns_raises(tmp_path: Path) -> None:
    p = tmp_path / "bad.csv"
    p.write_text("name,value\nSquat,Back Squat\n")
    with pytest.raises(ValueError, match="original.*target"):
        load_swap_map(str(p))


def test_load_swap_map_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_swap_map(str(tmp_path / "nonexistent.csv"))


@pytest.mark.parametrize(
    "original, passthrough, expected",
    [
        ("squat", True, "Back Squat"),  # exact match
        ("Squat", True, "Back Squat"),  # case-insensitive
        ("SQUAT", True, "Back Squat"),  # uppercase
        ("lunge", True, "lunge"),  # passthrough
        ("lunge", False, "Unknown"),  # no passthrough
        (None, True, None),  # None left alone
    ],
)
def test_make_string_swap(original, passthrough, expected) -> None:
    rows = [{"exercise_name": original}]
    result = make_string_swap(
        "exercise_name",
        {"squat": "Back Squat"},
        rows=rows,
        default_passthrough=passthrough,
    )
    assert result[0]["exercise_name"] == expected


def test_make_string_swap_skips_missing_column() -> None:
    rows = [{"other_col": "value"}]
    result = make_string_swap("exercise_name", {"squat": "Back Squat"}, rows=rows)
    assert result[0] == {"other_col": "value"}


@pytest.mark.parametrize(
    "lbs, expected_kg",
    [
        (100.0, 45.359),
        (0.0, 0.0),
        (2.20462, 1.0),
        (None, None),
    ],
)
def test_convert_lbs_to_kg(lbs, expected_kg) -> None:
    rows = [{"weight_lbs": lbs}]
    result = convert_lbs_to_kg("weight_lbs", "weight_kg", rows=rows)
    if expected_kg is None:
        assert result[0]["weight_kg"] is None
    else:
        assert result[0]["weight_kg"] == pytest.approx(expected_kg, rel=1e-3)


@pytest.mark.parametrize("bad_value", ["heavy", "", []])
def test_convert_lbs_to_kg_bad_values_give_none(bad_value) -> None:
    rows = [{"weight_lbs": bad_value}]
    result = convert_lbs_to_kg("weight_lbs", "weight_kg", rows=rows)
    assert result[0]["weight_kg"] is None


def test_convert_row_id_to_rep_number_basic() -> None:
    rows = [
        make_row(exercise_name="Squat", date="2024-01-01"),
        make_row(exercise_name="Squat", date="2024-01-01"),
        make_row(exercise_name="Squat", date="2024-01-01"),
        make_row(exercise_name="Deadlift", date="2024-01-01"),
        make_row(exercise_name="Deadlift", date="2024-01-01"),
    ]
    result = convert_row_id_to_rep_number(rows=rows)
    assert [r["rep_id"] for r in result] == [1, 2, 3, 1, 2]


def test_convert_row_id_to_rep_number_resets_across_dates() -> None:
    rows = [
        make_row(exercise_name="Squat", date="2024-01-01"),
        make_row(exercise_name="Squat", date="2024-01-01"),
        make_row(exercise_name="Squat", date="2024-01-02"),  # new date → resets
    ]
    result = convert_row_id_to_rep_number(rows=rows)
    assert [r["rep_id"] for r in result] == [1, 2, 1]


@pytest.mark.parametrize(
    "date, time, expected_ts",
    [
        ("2024-01-01", "08:00", "2024-01-01 08:00:00"),
        ("2019-04-30", "18:47", "2019-04-30 18:47:00"),
        ("2000-12-31", "00:00", "2000-12-31 00:00:00"),
    ],
)
def test_set_first_timestamp_per_workout_single_date(date, time, expected_ts) -> None:
    rows = [make_row(date=date, time=time), make_row(date=date, time=time)]
    result = set_first_timestamp_per_workout(rows=rows)
    assert all(r["timestamp"] == expected_ts for r in result)


def test_set_first_timestamp_per_workout_uses_first_time_for_date() -> None:
    """All rows on the same date share the timestamp of the first row."""
    rows = [
        make_row(date="2024-01-01", time="07:30"),
        make_row(date="2024-01-01", time="08:45"),  # ignored — same date
    ]
    result = set_first_timestamp_per_workout(rows=rows)
    assert result[0]["timestamp"] == result[1]["timestamp"] == "2024-01-01 07:30:00"


def test_set_first_timestamp_per_workout_new_date_gets_new_timestamp() -> None:
    rows = [
        make_row(date="2024-01-01", time="07:30"),
        make_row(date="2024-01-02", time="09:00"),
    ]
    result = set_first_timestamp_per_workout(rows=rows)
    assert result[0]["timestamp"] == "2024-01-01 07:30:00"
    assert result[1]["timestamp"] == "2024-01-02 09:00:00"


BASE_ROW = {
    **make_row(),
    "timestamp": "2024-01-01 08:00:00",
    "rep_id": 2,
    "weight_kg": 45.359,
}


@pytest.mark.parametrize(
    "weight_unit, expected_weight",
    [
        (WeightUnit.Kg, 45.359),
        (WeightUnit.Lbs, 100.0),
    ],
)
def test_shape_to_output_weight_unit(weight_unit, expected_weight) -> None:
    result = shape_to_output(weight_unit, rows=[dict(BASE_ROW)])
    assert result[0]["Weight"] == expected_weight


def test_shape_to_output_fixed_fields() -> None:
    result = shape_to_output(WeightUnit.Kg, rows=[dict(BASE_ROW)])
    row = result[0]
    assert row["Workout Name"] == "Backfilled"
    assert row["Duration"] == "1m"
    assert row["Distance"] == 0
    assert row["Seconds"] == 0
    assert row["Workout Notes"] == ""
    assert row["RPE"] == ""


def test_shape_to_output_mapped_fields() -> None:
    src = {**BASE_ROW, "exercise_name": "Deadlift", "note": "felt good", "rep_id": 3}
    result = shape_to_output(WeightUnit.Kg, rows=[src])
    row = result[0]
    assert row["Exercise Name"] == "Deadlift"
    assert row["Notes"] == "felt good"
    assert row["Set Order"] == 3
    assert row["Date"] == "2024-01-01 08:00:00"


def test_shape_to_output_columns_match_schema() -> None:
    result = shape_to_output(WeightUnit.Kg, rows=[dict(BASE_ROW)])
    assert list(result[0].keys()) == OUTPUT_COLUMNS


def test_write_csv_header_and_rows(tmp_path: Path) -> None:
    rows = [
        {col: f"{col}-val" for col in OUTPUT_COLUMNS},
        {col: f"{col}-val2" for col in OUTPUT_COLUMNS},
    ]
    out = tmp_path / "out.csv"
    write_csv(rows, str(out))

    with open(out, newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == OUTPUT_COLUMNS
        written = list(reader)
    assert len(written) == 2
    assert written[0]["Date"] == "Date-val"git remote add origin git@github.com:smonaco47/simple-workout-log-to-strong.git


def test_write_csv_extra_columns_ignored(tmp_path: Path) -> None:
    rows = [{**{col: "v" for col in OUTPUT_COLUMNS}, "extra_col": "should_be_gone"}]
    out = tmp_path / "out.csv"
    write_csv(rows, str(out))

    with open(out, newline="") as f:
        reader = csv.DictReader(f)
        assert "extra_col" not in (reader.fieldnames or [])


def test_write_csv_empty_rows_writes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "empty.csv"
    write_csv([], str(out))
    assert not out.exists()


def test_write_csv_custom_columns(tmp_path: Path) -> None:
    rows = [{"exercise_name": "Squat", "count": 5}]
    out = tmp_path / "names.csv"
    write_csv(rows, str(out), out_columns=None)

    with open(out, newline="") as f:
        reader = csv.DictReader(f)
        assert set(reader.fieldnames) == {"exercise_name", "count"}  # type: ignore
