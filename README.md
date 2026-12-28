# pii-scanner

**English** | [한국어](README.ko.md)

> A **read-only** scanner that walks document folders, finds **unmasked Korean personal data (PII)**, and reports it as Excel and HTML.

Findings are recorded only as a **masked snippet plus a location**, never as the original value, so the report itself cannot become another copy of the leaked data.

---

## What it detects

| Type | Risk | Validation |
|---|---|---|
| Resident Registration Number (주민등록번호) | 🔴 Critical | Birth date + gender code + **checksum** ([measured](#benchmarks)) |
| Alien Registration Number (외국인등록번호) | 🔴 Critical | Birth date + gender code (5–8). **Off by default** (`--enable foreign`) |
| Passport number | 🔴 Critical | Format (presumed) |
| Driver's license number | 🔴 Critical | Format (presumed) |
| Mobile phone | 🟠 High | Format |
| Email | 🟡 Medium | Format |
| Landline / main business number | 🟢 Low | Format |

The four Critical types are *unique identifiers* under Korea's Personal Information Protection Act (PIPA Enforcement Decree, Art. 19).

Every hit is classified as **exposed (🔴)** or **masked (🟢)**. Partially masked values are treated as exposed.

The Resident Registration Number checksum only applies to numbers issued **before the October 2020 reform**. Since then, the six digits after the gender code are assigned at random and there is no check digit. For birth dates on or after 2020-09-01, a checksum mismatch is therefore not grounds to discard a candidate; it is reported as *presumed* instead. People who changed their number keep their original birth date, so a post-reform number held by an older person can still be missed if its checksum fails.

The Alien Registration Number has no reliable checksum and produces many false positives, so it is **disabled by default**. Turn it on with `--enable foreign`. The report (the summary sheet and the HTML header) **always lists which types were not checked**, so a scan with a detector turned off is never mistaken for "none found".

## How it works

```
folders → [walk] → [extract text] → [detect PII] → [classify masking] → [report]
```

- **Read-only**: source files are never modified.
- **Per-file isolation**: corrupted or encrypted files don't stop the scan. Failures are recorded separately in the report.
- **Multiple roots**: scan several paths in one run (local folders, network shares, and sync folders all work the same way).
- **Precise locations**: line (`L42`) for text, page + line (`p.3 L17`) for PDF, cell (`Sheet1!B12`) for Excel.
- **Automatic false-positive removal**: Korean corporate registration numbers have the same 13-digit shape, and some pass both checksums. A post-filter drops Excel columns dominated by corporate numbers (≥3 hits in the column and ≥70% of them also pass the corporate checksum). Dropped counts are reported, not silently discarded.

Supported formats: `.txt` `.csv` `.hwpx` `.docx` `.xlsx` `.xls` `.pdf`. `.hwp` (legacy Hangul binary) needs the `[hwp]` extra. OCR for images (`.png` `.jpg` `.jpeg`) and scanned PDFs needs the `[ocr]` extra.

## Benchmarks

Synthetic data only, fixed seed. Reproduce with `python examples/benchmark_synthetic.py`.

| Measured | Result |
|---|---|
| Random 13-digit numbers wrongly flagged as a Resident Registration Number | 1,327 of 1,000,000 (0.13%) |
| Numbers that start like a real one (birth date + gender code) but end in random digits, wrongly flagged | 20,063 of 200,000 (10.0%) |
| Valid synthetic numbers found when written with a hyphen, en dash, full-width hyphen, space, tab, no-break space or no separator | 100% (20,000 of each) |
| Memory per stored cell location, compared with keeping one label string per cell | 16 B instead of 160 B |
| Looking up line numbers for 200,000 hits in a 10.7 MB CSV | about 0.2 s; recounting from the start of the file for every hit would take over 10 minutes (extrapolated) |

The second row is the limit of a one-digit checksum: about one in ten date-shaped numbers passes by chance. These figures come from generated strings, not real documents. Counts and percentages were produced with Python 3.15; timings depend on the machine.

## Installation

Requires Python 3.11+.

```bash
pip install -e ".[dev]"                  # base (local folder scanning)
pip install -e ".[dev,hwp]"              # + .hwp support
pip install -e ".[dev,ocr]"              # + OCR for images and scanned PDFs (needs system packages: tesseract, tesseract-ocr-kor, poppler-utils)
pip install -e ".[dev,dropbox]"          # + Dropbox API connector (read-only)
```

## Usage

```bash
# 1) Generate synthetic demo data and scan it (safe to try)
python examples/make_demo_data.py demo_data
pii-scan demo_data --out /tmp/pii-report

# Same thing without an editable install
python -m pii_scanner.cli demo_data --out /tmp/pii-report

# 2) Scan several folders at once
pii-scan ./folderA ./folderB --out /tmp/pii-report

# 3) Turn detectors off / on (keys: rrn foreign passport driver phone landline email)
pii-scan ./docs --out /tmp/pii-report --disable landline --disable email
pii-scan ./docs --out /tmp/pii-report --enable foreign      # enable the off-by-default Alien Registration Number

# 4) Scan Dropbox (read-only, resumable)
pii-scan auth --app-key <your Dropbox app key> --profile work   # once: stores a refresh token
pii-scan dropbox --root "/folder to scan" --out /tmp/pii-report --profile work
```

Dropbox notes:
- Files are downloaded to the system temp directory and **deleted immediately after scanning** (they never pass through a sync folder).
- Progress is saved, so **re-running the same command resumes** an interrupted scan (`--scan-id` separates scan states).
- `--namespace team` scans the team space root; `--workers` controls parallelism.
- Credentials are stored in `~/.config/pii-scanner/` with owner-only permissions (0600).

Output:
- `/tmp/pii-report/report.xlsx`: details (findings / errors / encrypted / summary sheets)
  - The top of the `summary` sheet records **scan time, tool version, types checked, and types not checked**.
  - In the `errors` sheet, the `구분` (category) column separates **access failures** (a folder couldn't be read) from **file processing failures**.
- `/tmp/pii-report/report.html`: a summary dashboard (KPI cards, counts by type, highest-risk files, masked snippets)

Report labels and the dashboard are in Korean, since the tool targets Korean organizations.

## Masking-rate KPI

```
masking rate = masked / (exposed + masked) × 100%
```

Re-running scans over time lets you track **how much the masking rate improves**. It is computed per PII type and overall.

> ⚠️ Masking can be judged for Resident/Alien Registration Numbers, passport numbers, driver's license numbers, and mobile numbers.
> Email and landline hits can't be recognized in masked form, so they always count as exposed. The overall rate may look low depending on the mix of types.

## Security principles

This tool is designed not to commit the leak it's meant to prevent.

1. **Raw PII never goes into the report.** Only masked snippets (`900101-1******`, `010-****-5678`) and locations are kept.
2. **Error messages are sanitized.** Parsing libraries sometimes embed file contents in exception messages (for example, xlrd includes the first bytes of the file). Only the exception *type* is recorded.
3. **Read-only.** Source files are never modified.
4. **Synthetic data only.** Every value in `tests/` and `examples/` is fake (no real people).
5. The last four digits of phone numbers are kept, following the standard Korean masking format.
6. **The Dropbox connector is read-only too.** Files are downloaded to the system temp directory and deleted right after scanning; tokens are stored only in owner-only (0600) files.

> ⚠️ When scanning real data, the resulting report is also **sensitive**. Store it somewhere safe.

## Project structure

```
pii_scanner/
├── core/
│   ├── detectors/    per-type PII detectors (thin interface + registry)
│   ├── extractors/   per-format text extractors (+ ocr.py for images and scanned PDFs)
│   ├── masking.py    exposed/masked classification helpers
│   ├── checksum.py   RRN checksum, corporate registration checksum, Luhn
│   ├── locate.py     hit location (line / page / cell)
│   ├── postfilter.py false-positive post-filters (corporate-number columns, etc.)
│   └── scanner.py    pipeline assembly (including parallel scanning)
├── connectors/       data sources (local_fs, dropbox) + resume state and credentials
├── reporters/        Excel, HTML, aggregation (KPI)
├── cli.py            command-line entry point (local / auth / dropbox)
└── config.py         detector on/off, excluded paths, extensions
```

Extension points: to add a PII type, add a file under `detectors/` and register it in `detectors/__init__.py`. To add a format, add a file under `extractors/`, register it in `_MAP` in `extractors/__init__.py`, and add the extension to `config.ScanConfig.extensions`. Each only needs to implement the thin interface in its `base.py`.

## Development / testing

```bash
python -m pytest -q          # full test suite
```

Exit codes: `0` success · `1` cannot run (credential or path error) · `2` argument error · `3` scan completed but some folders couldn't be read · `130` interrupted by user.

Tests use synthetic data only. `tests/test_security_no_raw.py` is a regression test that checks **no raw PII leaks into reports**.

## Roadmap

- ~~Report locations down to **page / row / cell**~~ ✅ Done
- ~~Cloud storage API connector~~ ✅ Done (Dropbox)
- ~~OCR (scanned images, image-only PDFs)~~ ✅ Done
- Database connectors
- Names and addresses (dictionary / NER), sensitive data (health, criminal records, etc.)
- `.doc` (legacy MS Word) support
- Better full `.hwp` extraction, handling encrypted documents

## License

[MIT](LICENSE) © 2026 Hoyeong Jeon
