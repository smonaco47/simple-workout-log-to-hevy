# Simple workout log to Hevy converter

This script converts a simple workout log export (which is sqlite under the hood) to the same format as the Strong app. This
allows for importing into Hevy.

## Requirements

Dev tools:

```bash
poetry install --with dev
```

## Usage

When downloading the backup from Simple Workout Log, it has a .bak extension. You can change this to a .db to be consistent with sqlite.

```bash
python sqlite_to_csv.py convert-to-csv path/to/database.db --out output.csv --name_map path/to/name/map.csv
```

To help with mapping the names, there's a utility which will output all unique exercise names from the sql lite database and their counts.
The convert-to-csv task expects columns `original,target`. If the map file is only a subset, then original names are kept.

```bash
python sqlite_to_csv.py extract-exercise-names-from-sql-lite path/to/database.db --out name_map.csv
```

## Linting

### ruff

```bash
ruff check --fix .  # auto-fix where possible
ruff format .       # format
```

### mypy

```bash
mypy sqlite_to_csv.py
```
