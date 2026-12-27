#!/usr/bin/env python3
"""Download, verify, and convert Anthropic's public datasets to ZSTD Parquet.

Datasets covered:
1. Your thoughts on AI (Dec 10, 2026) — CC BY 4.0
   187,098 public Anthropic Interviewer transcripts (Parquet, ~273 MB).
   NOTE: By downloading this dataset, you agree not to try to identify or contact
   anyone represented in it.
2. Anthropic Interviewer (Dec 2025) — CC-BY
   1,250 professional interview transcripts (workforce, creatives, scientists).
3. Anthropic Economic Index (v1.0, release-2026-10, published Dec 15, 2026) — CC-BY
   Canonical monthly dataset (claude_ai, 1p_api, claude_code) plus companion
   labor_market_impacts/2026_12 and robot_exposure modules.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from tqdm import tqdm

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PARQUET_DIR = DATA_DIR / "parquet"

THOUGHTS_URL = (
    "https://www.anthropic.com/institute/your-thoughts-on-ai/download/"
    "transcripts.parquet"
)
INTERVIEWER_BASE = (
    "https://huggingface.co/datasets/Anthropic/AnthropicInterviewer/resolve/main"
)
AEI_BASE = "https://huggingface.co/datasets/Anthropic/EconomicIndex/resolve/main"

INTERVIEWER_FILES = [
    "README.md",
    "interview_transcripts/workforce_transcripts.csv",
    "interview_transcripts/creatives_transcripts.csv",
    "interview_transcripts/scientists_transcripts.csv",
]

AEI_CANONICAL_FILES = [
    "README.md",
    "v1.0/manifest.json",
    "v1.0/README.md",
    "v1.0/claude_ai.csv",
    "v1.0/1p_api.csv",
    "v1.0/claude_code.csv",
    "labor_market_impacts/README.md",
    "labor_market_impacts/2026_12/job_exposure.csv",
    "labor_market_impacts/2026_12/task_penetration.csv",
    "labor_market_impacts/2026_12/task_matches.csv",
    "robot_exposure/README.md",
    "robot_exposure/robot_exposure_occupations.csv",
    "robot_exposure/robot_exposure_tasks.csv",
]


def stream_download(
    url: str,
    dest: Path,
    force: bool = False,
    expected_bytes: int | None = None,
    max_retries: int = 4,
) -> Path:
    """Stream a file from URL to dest with retry and skip-if-complete checks."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        local_size = dest.stat().st_size
        if expected_bytes is not None and local_size == expected_bytes:
            print(f"[skip] {dest.relative_to(REPO_ROOT)} ({local_size:,} bytes OK)")
            return dest
        if expected_bytes is None and local_size > 0:
            # Confirm remote content-length if available.
            try:
                head = requests.head(url, allow_redirects=True, timeout=30)
                remote_len = head.headers.get("Content-Length")
                if remote_len and int(remote_len) == local_size:
                    print(
                        f"[skip] {dest.relative_to(REPO_ROOT)} ({local_size:,} bytes OK)"
                    )
                    return dest
                if not remote_len and head.status_code == 200:
                    print(f"[skip] {dest.relative_to(REPO_ROOT)} ({local_size:,} bytes)")
                    return dest
            except requests.RequestException:
                print(
                    f"[skip] {dest.relative_to(REPO_ROOT)} "
                    f"({local_size:,} bytes, HEAD unavailable)"
                )
                return dest

    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, max_retries + 1):
        try:
            print(f"[download] {url} -> {dest.relative_to(REPO_ROOT)} (try {attempt})")
            with requests.get(
                url, stream=True, allow_redirects=True, timeout=(30, 120)
            ) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("Content-Length") or 0) or None
                with (
                    open(tmp, "wb") as fh,
                    tqdm(
                        total=total,
                        unit="B",
                        unit_scale=True,
                        unit_divisor=1024,
                        desc=dest.name,
                        disable=not sys.stderr.isatty(),
                    ) as bar,
                ):
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            fh.write(chunk)
                            bar.update(len(chunk))
            actual_size = tmp.stat().st_size
            if total is not None and actual_size != total:
                raise IOError(
                    f"Incomplete download for {dest.name}: "
                    f"got {actual_size} bytes, expected {total}"
                )
            tmp.replace(dest)
            print(f"[done] {dest.relative_to(REPO_ROOT)} ({actual_size:,} bytes)")
            return dest
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] Attempt {attempt} failed for {dest.name}: {exc}")
            if tmp.exists():
                tmp.unlink()
            if attempt == max_retries:
                raise
            sleep_s = 2**attempt
            print(f"[retry] Sleeping {sleep_s}s before retry...")
            time.sleep(sleep_s)
    raise RuntimeError(f"Unreachable retry loop for {url}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_thoughts(force: bool = False) -> None:
    print("\n=== 1/3: Your thoughts on AI (Dec 10, 2026) ===")
    print(
        "License: CC BY 4.0 | Source: https://www.anthropic.com/institute/your-thoughts-on-ai/download/\n"
        "Condition: By downloading this data, you agree NOT to attempt to identify "
        "or contact any participant."
    )
    dest = RAW_DIR / "your_thoughts_on_ai" / "transcripts.parquet"
    stream_download(THOUGHTS_URL, dest, force=force)
    con = duckdb.connect()
    rows = con.execute(
        f"SELECT COUNT(*) FROM read_parquet('{dest.as_posix()}')"
    ).fetchone()[0]
    print(f"[verify] transcripts.parquet row count: {rows:,}")


def download_interviewer(force: bool = False) -> None:
    print("\n=== 2/3: Anthropic Interviewer (Dec 2025) ===")
    print(
        "License: CC-BY | Source: https://huggingface.co/datasets/Anthropic/AnthropicInterviewer"
    )
    base_dir = RAW_DIR / "anthropic_interviewer"
    for rel in INTERVIEWER_FILES:
        stream_download(f"{INTERVIEWER_BASE}/{rel}", base_dir / rel, force=force)

    csv.field_size_limit(sys.maxsize)
    cohort_files = [
        ("workforce", base_dir / "interview_transcripts/workforce_transcripts.csv"),
        ("creatives", base_dir / "interview_transcripts/creatives_transcripts.csv"),
        ("scientists", base_dir / "interview_transcripts/scientists_transcripts.csv"),
    ]
    records: list[dict[str, object]] = []
    assistant_re = re.compile(r"(?:^|\n\s*)(?:Assistant|AI):")
    user_re = re.compile(r"(?:^|\n\s*)User:")
    for cohort, csv_path in cohort_files:
        with open(csv_path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                text = row["text"] or ""
                records.append(
                    {
                        "cohort": cohort,
                        "transcript_id": row["transcript_id"],
                        "text": text,
                        "char_length": len(text),
                        "approx_assistant_turns": len(assistant_re.findall(text)),
                        "approx_user_turns": len(user_re.findall(text)),
                    }
                )

    out_path = PARQUET_DIR / "anthropic_interviewer" / "interviews.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("cohort", pa.string()),
            ("transcript_id", pa.string()),
            ("text", pa.string()),
            ("char_length", pa.int64()),
            ("approx_assistant_turns", pa.int32()),
            ("approx_user_turns", pa.int32()),
        ]
    )
    table = pa.Table.from_pylist(records, schema=schema)
    pq.write_table(table, out_path, compression="zstd")
    print(
        f"[verify] {out_path.relative_to(REPO_ROOT)}: {table.num_rows:,} rows "
        f"({out_path.stat().st_size:,} bytes)"
    )


def convert_csv_to_parquet(
    con: duckdb.DuckDBPyConnection,
    csv_path: Path,
    out_path: Path,
    columns_sql: str | None = None,
    force: bool = False,
) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and not force:
        count = con.execute(
            f"SELECT COUNT(*) FROM read_parquet('{out_path.as_posix()}')"
        ).fetchone()[0]
        print(
            f"[skip] {out_path.relative_to(REPO_ROOT)} "
            f"({count:,} rows, {out_path.stat().st_size:,} bytes)"
        )
        return count

    csv_lit = csv_path.as_posix().replace("'", "''")
    out_lit = out_path.as_posix().replace("'", "''")
    if columns_sql:
        reader = (
            f"read_csv('{csv_lit}', header=true, columns={columns_sql}, "
            "all_varchar=false, auto_detect=false)"
        )
    else:
        reader = f"read_csv_auto('{csv_lit}', header=true)"

    t0 = time.time()
    con.execute(
        f"COPY (SELECT * FROM {reader}) TO '{out_lit}' "
        "(FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    count = con.execute(
        f"SELECT COUNT(*) FROM read_parquet('{out_lit}')"
    ).fetchone()[0]
    elapsed = time.time() - t0
    print(
        f"[parquet] {out_path.relative_to(REPO_ROOT)}: {count:,} rows, "
        f"{out_path.stat().st_size:,} bytes ({elapsed:.1f}s)"
    )
    return count


def download_economic_index(force: bool = False, include_legacy: bool = False) -> None:
    print("\n=== 3/3: Anthropic Economic Index (v1.0, Dec 15, 2026) ===")
    print(
        "License: CC-BY | Source: https://huggingface.co/datasets/Anthropic/EconomicIndex"
    )
    base_dir = RAW_DIR / "economic_index"
    for rel in AEI_CANONICAL_FILES:
        stream_download(f"{AEI_BASE}/{rel}", base_dir / rel, force=force)

    manifest_path = base_dir / "v1.0/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    print("[verify] Checking SHA-256 checksums against v1.0/manifest.json...")
    for fname, meta in manifest["files"].items():
        fpath = base_dir / "v1.0" / fname
        actual = sha256_file(fpath)
        expected = meta["sha256"]
        if actual != expected:
            raise ValueError(
                f"SHA-256 mismatch for v1.0/{fname}: got {actual}, expected {expected}"
            )
        print(f"  [sha256 OK] v1.0/{fname}")

    con = duckdb.connect()
    pq_dir = PARQUET_DIR / "economic_index"
    v1_cols = (
        "{"
        "'date_start': 'DATE', "
        "'date_end': 'DATE', "
        "'geo_id': 'VARCHAR', "
        "'geo_level': 'VARCHAR', "
        "'category_name': 'VARCHAR', "
        "'hierarchy_level': 'BIGINT', "
        "'metric_id': 'VARCHAR', "
        "'value': 'DOUBLE', "
        "'node_name': 'VARCHAR', "
        "'node_external_id': 'VARCHAR'"
        "}"
    )

    for src_name in ("claude_ai", "1p_api", "claude_code"):
        cnt = convert_csv_to_parquet(
            con,
            base_dir / "v1.0" / f"{src_name}.csv",
            pq_dir / f"v1_0_{src_name}.parquet",
            columns_sql=v1_cols,
            force=force,
        )
        expected_rows = manifest["files"][f"{src_name}.csv"]["rows"]
        if cnt != expected_rows:
            raise ValueError(
                f"Row count mismatch for v1.0/{src_name}.csv: "
                f"got {cnt}, expected {expected_rows}"
            )

    convert_csv_to_parquet(
        con,
        base_dir / "labor_market_impacts/2026_12/job_exposure.csv",
        pq_dir / "labor_job_exposure_2026_12.parquet",
        columns_sql=(
            "{'occ_code': 'VARCHAR', 'title': 'VARCHAR', 'observed_exposure': 'DOUBLE'}"
        ),
        force=force,
    )
    convert_csv_to_parquet(
        con,
        base_dir / "labor_market_impacts/2026_12/task_penetration.csv",
        pq_dir / "labor_task_penetration_2026_12.parquet",
        columns_sql="{'task': 'VARCHAR', 'penetration': 'DOUBLE'}",
        force=force,
    )
    convert_csv_to_parquet(
        con,
        base_dir / "labor_market_impacts/2026_12/task_matches.csv",
        pq_dir / "labor_task_matches_2026_12.parquet",
        columns_sql=(
            "{"
            "'onetsoc_code_20_1': 'VARCHAR', "
            "'task_id_20_1': 'VARCHAR', "
            "'task_20_1': 'VARCHAR', "
            "'task_27_2': 'VARCHAR', "
            "'onetsoc_code_27_2': 'VARCHAR', "
            "'match': 'VARCHAR'"
            "}"
        ),
        force=force,
    )
    convert_csv_to_parquet(
        con,
        base_dir / "robot_exposure/robot_exposure_occupations.csv",
        pq_dir / "robot_exposure_occupations.parquet",
        columns_sql=(
            "{"
            "'onetsoc_code': 'VARCHAR', "
            "'occupation_title': 'VARCHAR', "
            "'robot_exposure_index': 'DOUBLE'"
            "}"
        ),
        force=force,
    )
    convert_csv_to_parquet(
        con,
        base_dir / "robot_exposure/robot_exposure_tasks.csv",
        pq_dir / "robot_exposure_tasks.parquet",
        columns_sql=(
            "{"
            "'onetsoc_code': 'VARCHAR', "
            "'occupation_title': 'VARCHAR', "
            "'task_id': 'VARCHAR', "
            "'task_statement': 'VARCHAR', "
            "'time_share': 'DOUBLE', "
            "'physical': 'VARCHAR', "
            "'exposure_tier': 'VARCHAR', "
            "'reasoning': 'VARCHAR', "
            "'instances': 'VARCHAR', "
            "'sources': 'VARCHAR'"
            "}"
        ),
        force=force,
    )

    if include_legacy:
        print("\n[legacy] --include-legacy-aei requested; fetching prior release READMEs...")
        tree_url = (
            "https://huggingface.co/api/datasets/Anthropic/EconomicIndex/tree/main"
            "?recursive=true"
        )
        entries = requests.get(tree_url, timeout=60).json()
        legacy_files = [
            e["path"]
            for e in entries
            if e.get("type") == "file" and e["path"].startswith("release_")
        ]
        for rel in legacy_files:
            stream_download(f"{AEI_BASE}/{rel}", base_dir / rel, force=force)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download and convert Anthropic public datasets to ZSTD Parquet."
    )
    parser.add_argument(
        "--datasets",
        nargs="+",
        choices=["all", "thoughts", "interviewer", "economic"],
        default=["all"],
        help="Which datasets to download (default: all).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download and reconvert even if files already exist.",
    )
    parser.add_argument(
        "--include-legacy-aei",
        action="store_true",
        help="Also download historical Economic Index release_* directories.",
    )
    args = parser.parse_args()

    selected = set(args.datasets)
    if "all" in selected:
        selected = {"thoughts", "interviewer", "economic"}

    if "thoughts" in selected:
        download_thoughts(force=args.force)
    if "interviewer" in selected:
        download_interviewer(force=args.force)
    if "economic" in selected:
        download_economic_index(
            force=args.force, include_legacy=args.include_legacy_aei
        )

    print("\nAll requested datasets downloaded and verified.")


if __name__ == "__main__":
    main()
