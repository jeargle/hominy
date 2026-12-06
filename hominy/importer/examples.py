"""Load the example data sets in ``examples/`` (fictional people).

Usage::

    uv run hominy-example            # list the data sets
    uv run hominy-example family     # load one
    uv run hominy-example all        # load all of them

Each data set becomes its own Project. Loading one twice is refused.
"""

import sys
from pathlib import Path

EXAMPLES_DIR = Path(__file__).resolve().parents[2] / "examples"


def available() -> dict[str, Path]:
    """Data set name -> file."""
    return {p.stem: p for p in sorted(EXAMPLES_DIR.glob("*.json"))}


def main(argv: list[str] | None = None) -> int:
    import hominy.main.registry  # noqa: F401  (load every model)
    from hominy.importer.api import import_dataset
    from hominy.main.api import DuplicateError
    from hominy.main.db import SessionLocal

    argv = sys.argv[1:] if argv is None else argv
    sets = available()
    if not argv:
        print("Example data sets (load with: hominy-example <name> | all):")
        for name in sets:
            print(f"  {name}")
        return 0
    names = list(sets) if argv == ["all"] else argv
    missing = [n for n in names if n not in sets]
    if missing:
        print(f"No such data set: {', '.join(missing)}", file=sys.stderr)
        return 1
    status = 0
    with SessionLocal() as session:
        for name in names:
            try:
                result = import_dataset(session, sets[name].read_text())
            except DuplicateError as e:
                print(f"{name}: skipped, {e}", file=sys.stderr)
                status = 1
                continue
            print(
                f"{name}: {len(result['elements'])} elements, "
                f"{result['relationships']} relationships, "
                f"project {result['project_uuid']}"
            )
    return status


if __name__ == "__main__":
    sys.exit(main())
