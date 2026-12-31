"""Find prompts that stop fitting after a tokenizer or context-window change."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sys
from typing import Callable, Iterable, Iterator, TextIO


@dataclass(frozen=True)
class Counts:
    """Token counts for the same request under two configurations."""

    id: str
    before: int
    after: int


@dataclass(frozen=True)
class Crossing:
    id: str
    before: int
    after: int
    over_by: int


@dataclass(frozen=True)
class Report:
    before_budget: int
    after_budget: int
    requests: int
    before_total: int
    after_total: int
    newly_over: int
    recovered: int
    still_over: int
    examples: tuple[Crossing, ...]

    @property
    def delta(self) -> int:
        return self.after_total - self.before_total

    def to_dict(self) -> dict:
        return {**asdict(self), "delta": self.delta}

    def summary(self) -> str:
        lines = [
            f"Input budget   {self.before_budget} -> {self.after_budget}",
            f"Total tokens   {self.before_total} -> {self.after_total} ({self.delta:+d})",
            f"Requests       {self.requests}",
            f"Newly over     {self.newly_over}",
            f"Recovered      {self.recovered}",
            f"Still over     {self.still_over}",
        ]
        for row in self.examples:
            label = json.dumps(row.id, ensure_ascii=True)
            lines.append(
                f"  {label}  {row.before} -> {row.after}  ({row.over_by} over)"
            )
        return "\n".join(lines)


def _integer(value: int, name: str) -> int:
    # JSON booleans become Python ints for isinstance checks.
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _validate(row: Counts) -> None:
    if not isinstance(row.id, str) or not row.id.strip():
        raise ValueError("id must be a non-empty string")
    _integer(row.before, "before")
    _integer(row.after, "after")


def count_texts(
    samples: Iterable[tuple[str, str]],
    before: Callable[[str], int],
    after: Callable[[str], int],
) -> Iterator[Counts]:
    """Apply two token counters to each (id, text) pair without storing the text."""
    for key, text in samples:
        yield Counts(key, before(text), after(text))


def audit(
    rows: Iterable[Counts],
    window: int,
    *,
    new_window: int | None = None,
    reserve: int = 0,
    examples: int = 5,
) -> Report:
    """Check full input counts, keeping the first few newly overflowing IDs."""
    _integer(window, "window")
    if new_window is None:
        new_window = window
    _integer(new_window, "new window")
    _integer(reserve, "reserve")
    _integer(examples, "examples")
    if reserve >= min(window, new_window):
        raise ValueError("each window must be greater than the reserve")
    old_limit, new_limit = window - reserve, new_window - reserve
    old_total = new_total = newly_over = recovered = still_over = 0
    seen: set[str] = set()
    first: list[Crossing] = []
    for i, row in enumerate(rows, start=1):
        try:
            _validate(row)
        except ValueError as exc:
            raise ValueError(f"record {i}: {exc}") from None
        if row.id in seen:
            raise ValueError(f"record {i}: duplicate id")
        seen.add(row.id)
        old_total += row.before
        new_total += row.after
        was_over = row.before > old_limit
        is_over = row.after > new_limit
        if is_over and not was_over:
            newly_over += 1
            if len(first) < examples:
                first.append(Crossing(row.id, row.before, row.after, row.after - new_limit))
        elif was_over and not is_over:
            recovered += 1
        elif was_over and is_over:
            still_over += 1
    if not seen:
        raise ValueError("no requests to compare")
    return Report(
        before_budget=old_limit,
        after_budget=new_limit,
        requests=len(seen),
        before_total=old_total,
        after_total=new_total,
        newly_over=newly_over,
        recovered=recovered,
        still_over=still_over,
        examples=tuple(first),
    )


def _fields(pairs: list[tuple]) -> dict:
    if len(pairs) != len(dict(pairs)):
        raise ValueError("duplicate JSON field")
    return dict(pairs)


def read_counts(lines: Iterable[str]) -> Iterator[Counts]:
    """Read one strict JSON object per non-blank line."""
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line, object_pairs_hook=_fields)
        except (ValueError, RecursionError):
            raise ValueError(f"line {number}: invalid JSON or duplicate field") from None
        if not isinstance(obj, dict) or obj.keys() != {"id", "before", "after"}:
            raise ValueError(f"line {number}: expected exactly id, before and after")
        row = Counts(**obj)
        try:
            _validate(row)
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from None
        yield row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", default="-", help="JSONL file, or - for stdin")
    parser.add_argument("--window", type=int, required=True, help="original context size")
    parser.add_argument("--new-window", type=int, help="new context size (default: same)")
    parser.add_argument("--reserve", type=int, default=0, help="tokens reserved for output")
    parser.add_argument("--examples", type=int, default=5, help="max newly over IDs to show")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--fail-on-new", action="store_true", help="exit 1 if a request stops fitting"
    )
    args = parser.parse_args(argv)

    def compare(stream: TextIO) -> Report:
        return audit(
            read_counts(stream),
            args.window,
            new_window=args.new_window,
            reserve=args.reserve,
            examples=args.examples,
        )

    try:
        if args.file == "-":
            report = compare(sys.stdin)
        else:
            with Path(args.file).open(encoding="utf-8") as stream:
                report = compare(stream)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report.to_dict()) if args.json else report.summary())
    return int(args.fail_on_new and report.newly_over > 0)


if __name__ == "__main__":
    raise SystemExit(main())
