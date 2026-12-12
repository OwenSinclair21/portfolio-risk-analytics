"""Read a local evidence CSV with required nonempty fields and traceable line numbers."""

from collections.abc import Iterator
import csv
from io import StringIO
from pathlib import Path


def required_rows(path: Path, columns: str, content: bytes | None = None) -> Iterator[tuple[int, dict[str, str]]]:
    source = (path.open(encoding="utf-8-sig", newline="") if content is None
              else StringIO(content.decode("utf-8-sig"), newline=""))
    with source as file:
        reader = csv.DictReader(file, strict=True)
        expected = columns.split()
        try:
            if sorted(reader.fieldnames or []) != sorted(expected):
                raise ValueError(f"{path.name}: expected columns {', '.join(expected)}.")
            for row in reader:
                if None in row or any(not (value or "").strip() for value in row.values()):
                    raise ValueError(f"{path.name} line {reader.line_num}: expected all fields.")
                yield reader.line_num, {key: value.strip() for key, value in row.items()}
        except csv.Error as error:
            raise ValueError(f"{path.name} line {reader.line_num}: {error}") from error
