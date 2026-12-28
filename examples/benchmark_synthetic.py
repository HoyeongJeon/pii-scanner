"""Reproducible benchmarks for pii-scanner. Synthetic data only, fixed seed.

Run from the repository root:  python examples/benchmark_synthetic.py
"""
import datetime
import random
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pii_scanner.core.detectors.rrn import RrnDetector  # noqa: E402
from pii_scanner.core.locate import CellLocationIndex, LineLocator  # noqa: E402
from pii_scanner.core.models import Status  # noqa: E402

RNG = random.Random(20261228)
WEIGHTS = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
FIRST, LAST = datetime.date(1940, 1, 1), datetime.date(2019, 12, 31)


def digits(n: int) -> str:
    return "".join(RNG.choices("0123456789", k=n))


def rrn_front() -> str:
    """Valid birth date + matching gender code (7 digits)."""
    day = FIRST + datetime.timedelta(days=RNG.randrange((LAST - FIRST).days + 1))
    return day.strftime("%y%m%d") + RNG.choice("12" if day.year < 2000 else "34")


def synthetic_rrn() -> str:
    """Checksum-valid but randomly generated number, not taken from any person."""
    body = rrn_front() + digits(5)
    return body + str((11 - sum(int(d) * w for d, w in zip(body, WEIGHTS)) % 11) % 10)


def false_positives(det: RrnDetector) -> None:
    n = 1_000_000
    hits = sum(any(True for _ in det.find(digits(13))) for _ in range(n))
    print(f"random 13-digit numbers flagged as RRN      : {hits:,} / {n:,} ({hits / n:.2%})")
    n = 200_000
    hits = sum(any(True for _ in det.find(rrn_front() + digits(6))) for _ in range(n))
    print(f"date-shaped numbers with a random tail      : {hits:,} / {n:,} ({hits / n:.1%})")


def recall(det: RrnDetector) -> None:
    n = 20_000
    for name, sep in (("hyphen", "-"), ("none", ""), ("space", " "), ("tab", "\t"),
                      ("no-break space", "\xa0"), ("en dash", "\u2013"),
                      ("full-width hyphen", "\uff0d")):
        found = 0
        for _ in range(n):
            v = synthetic_rrn()
            text = f"\uc8fc\ubbfc\ubc88\ud638 {v[:6]}{sep}{v[6:]} \uc5f0\ub77d\ucc98"
            found += any(h.status is Status.EXPOSED for h in det.find(text))
        print(f"recall, separator = {name:<24}: {found / n:.1%}")


def cell_index_memory(cells: int = 1_000_000) -> None:
    def measure(build):
        tracemalloc.start()
        keep = build()
        size = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        del keep
        return size / cells

    def with_labels():
        return [(i * 10, f"Sheet1!AB{i + 1}") for i in range(cells)]

    def with_arrays():
        index = CellLocationIndex()
        index.sheet("Sheet1")
        for i in range(cells):
            index.add(i * 10, i + 1, 28)
        return index

    before, after = measure(with_labels), measure(with_arrays)
    print(f"cell location memory, one label per cell    : {before:.0f} B/cell")
    print(f"cell location memory, CellLocationIndex     : {after:.0f} B/cell ({1 - after / before:.0%} less)")


def line_lookup(rows: int = 200_000, sample: int = 1_000) -> None:
    lines = [f"{i},name{i},010-{digits(4)}-{digits(4)},user{i}@example.com" for i in range(rows)]
    text = "\n".join(lines)
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1
    t0 = time.perf_counter()
    locator = LineLocator(text)
    for off in offsets:
        locator.label(off)
    fast = time.perf_counter() - t0
    picked = RNG.sample(offsets, sample)
    t0 = time.perf_counter()
    for off in picked:
        text.count("\n", 0, off)
    slow = (time.perf_counter() - t0) / sample * rows
    print(f"line lookup, {rows:,} hits, {len(text) / 1e6:.1f} MB CSV : {fast:.2f} s "
          f"(recounting from the start: ~{slow:.0f} s, extrapolated)")


if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}, seed 20261228")
    detector = RrnDetector(reference_year=2026)
    false_positives(detector)
    recall(detector)
    cell_index_memory()
    line_lookup()
