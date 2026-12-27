#!/usr/bin/env python3
"""Profile all three Anthropic public datasets using DuckDB and generate:
  - reports/profile_summary.json
  - docs/DATA_DICTIONARY.md

Datasets expected under data/:
  - data/raw/your_thoughts_on_ai/transcripts.parquet
  - data/parquet/anthropic_interviewer/interviews.parquet
  - data/parquet/economic_index/*.parquet
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
REPORTS_DIR = REPO_ROOT / "reports"
DOCS_DIR = REPO_ROOT / "docs"

THOUGHTS_PQ = DATA_DIR / "raw/your_thoughts_on_ai/transcripts.parquet"
INTERVIEWER_PQ = DATA_DIR / "parquet/anthropic_interviewer/interviews.parquet"
INTERVIEWER_RAW_DIR = DATA_DIR / "raw/anthropic_interviewer/interview_transcripts"
AEI_PQ_DIR = DATA_DIR / "parquet/economic_index"
AEI_RAW_DIR = DATA_DIR / "raw/economic_index"

NINE_MAIN_QUESTIONS = [
    "To start, what's the last thing you used AI for?",
    "Can you tell me about your most memorable moment with AI?",
    "Tell me about a time AI made something better, for you or for people around you. What happened?",
    "On the flip side, tell me about a time AI made something worse, for you or for people around you. What happened?",
    "Is there anything you've decided not to use AI for, or something you do use it for that makes you uneasy?",
    "Given what you've seen, is there anything about how the world works (work, school, healthcare, government) that you'd like AI to help change?",
    "Conversely, is there anything you wouldn't want AI to change?",
    "Given that, is there anything you'd want Anthropic to do, or do differently?",
    "Is there anything else about AI or its role in your life or society that you think is important for us to understand? Anything we didn't cover that you'd like to share?",
]

COUNTRY_GROUP_CODES = {
    "XD": "Other Europe and Central Asia",
    "XE": "Other Latin America and the Caribbean",
    "XG": "Other Sub-Saharan Africa",
    "XI": "Other East Asia and Pacific",
    "XZ": "Other countries",
}

METRIC_DESCRIPTIONS = {
    "usage_pct": "Share (%) of total usage relative to parent geography (global for countries, parent country for subregions).",
    "usage_per_capita_index": "Anthropic AI Usage Index (AUI): usage share / working-age (15–64, 2024) pop share. 1.0 = proportional. Countries vs. US states use separate denominators.",
    "pct": "Share (%) of the geography's total in this category node (for `onet`, `request`, or `soc_occupation`).",
    "multitasking_pct": "Share (%) of conversations involving more than one distinct task (`yes`).",
    "human_only_ability_pct": "Share (%) of tasks judged completable by a human without AI assistance.",
    "ai_autonomy_mean": "Mean degree of AI autonomy in task completion (1–5 scale).",
    "ai_education_years_mean": "Mean estimated formal education years needed to understand Claude's responses.",
    "human_education_years_mean": "Mean estimated formal education years needed to understand user prompts.",
    "human_only_time_mean": "Mean estimated time (hours) for a human to complete the task without AI.",
    "human_with_ai_time_mean": "Mean estimated time (minutes) for a human to complete the task with AI assistance.",
    "use_case_work_pct": "Share (%) classified as work.",
    "use_case_personal_pct": "Share (%) classified as personal.",
    "use_case_coursework_pct": "Share (%) classified as coursework.",
    "collaboration_bucket_automation_pct": "Share (%) in automation bucket (directive + feedback_loop), excluding `none`.",
    "collaboration_bucket_augmentation_pct": "Share (%) in augmentation bucket (task_iteration + learning + validation), excluding `none`.",
    "collaboration_directive_pct": "Share (%) classified as directive.",
    "collaboration_feedback_loop_pct": "Share (%) classified as feedback_loop.",
    "collaboration_task_iteration_pct": "Share (%) classified as task_iteration.",
    "collaboration_learning_pct": "Share (%) classified as learning.",
    "collaboration_validation_pct": "Share (%) classified as validation.",
    "collaboration_none_pct": "Share (%) classified as none.",
}


def fmt_bytes(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024
    return f"{n} B"


def pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def profile_thoughts(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    p = THOUGHTS_PQ.as_posix()
    pf = pq.ParquetFile(THOUGHTS_PQ)
    schema_cols = [
        {"name": r[0], "duckdb_type": r[1], "nullable": r[2] == "YES"}
        for r in con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{p}')"
        ).fetchall()
    ]
    embedded_readme = ""
    if pf.schema_arrow.metadata and b"README.txt" in pf.schema_arrow.metadata:
        embedded_readme = pf.schema_arrow.metadata[b"README.txt"].decode(
            "utf-8", errors="replace"
        )

    basics = con.execute(
        f"""
        SELECT
            COUNT(*) AS total_rows,
            SUM(CASE WHEN id IS NULL OR id = '' THEN 1 ELSE 0 END) AS missing_id,
            SUM(CASE WHEN country IS NULL THEN 1 ELSE 0 END) AS null_country,
            SUM(CASE WHEN country = '' THEN 1 ELSE 0 END) AS empty_country,
            COUNT(DISTINCT NULLIF(country, '')) AS distinct_nonempty_countries,
            SUM(CASE WHEN language IS NULL THEN 1 ELSE 0 END) AS null_language,
            SUM(CASE WHEN language = '' THEN 1 ELSE 0 END) AS empty_language,
            COUNT(DISTINCT NULLIF(language, '')) AS distinct_languages,
            SUM(CASE WHEN turns IS NULL OR len(turns) = 0 THEN 1 ELSE 0 END) AS empty_turns,
            SUM(CASE WHEN tags IS NULL OR len(tags) = 0 THEN 1 ELSE 0 END) AS empty_tags,
            SUM(CASE WHEN content_warnings IS NOT NULL AND len(content_warnings) > 0 THEN 1 ELSE 0 END) AS rows_with_warnings
        FROM read_parquet('{p}')
        """
    ).fetchone()
    total_rows = basics[0]

    top_countries = [
        {"country": r[0], "count": r[1], "pct": pct(r[1], total_rows)}
        for r in con.execute(
            f"""
            SELECT CASE WHEN country IS NULL OR country = '' THEN '<unrecorded>' ELSE country END AS c,
                   COUNT(*) AS n
            FROM read_parquet('{p}')
            GROUP BY 1 ORDER BY n DESC LIMIT 16
            """
        ).fetchall()
    ]

    top_languages = [
        {"language": r[0], "count": r[1], "pct": pct(r[1], total_rows)}
        for r in con.execute(
            f"""
            SELECT CASE WHEN language IS NULL OR language = '' THEN '<unrecorded>' ELSE language END AS l,
                   COUNT(*) AS n
            FROM read_parquet('{p}')
            GROUP BY 1 ORDER BY n DESC LIMIT 15
            """
        ).fetchall()
    ]

    warning_labels = [
        {"label": r[0], "count": r[1], "pct_of_interviews": pct(r[1], total_rows)}
        for r in con.execute(
            f"""
            SELECT w, COUNT(*) AS n
            FROM read_parquet('{p}'), UNNEST(content_warnings) AS u(w)
            GROUP BY 1 ORDER BY n DESC
            """
        ).fetchall()
    ]

    turn_stats = con.execute(
        f"""
        SELECT
            MIN(len(turns)) AS min_turns,
            PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY len(turns)) AS p25_turns,
            MEDIAN(len(turns)) AS median_turns,
            PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY len(turns)) AS p75_turns,
            PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY len(turns)) AS p95_turns,
            MAX(len(turns)) AS max_turns,
            ROUND(AVG(len(turns)), 2) AS avg_turns
        FROM read_parquet('{p}')
        """
    ).fetchone()

    role_stats = [
        {
            "role": r[0],
            "total_turns": r[1],
            "avg_chars": r[2],
            "median_chars": r[3],
            "p95_chars": r[4],
            "avg_words": r[5],
        }
        for r in con.execute(
            f"""
            SELECT
                t.role,
                COUNT(*) AS total_turns,
                ROUND(AVG(length(t.text)), 1) AS avg_chars,
                MEDIAN(length(t.text)) AS median_chars,
                PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY length(t.text)) AS p95_chars,
                ROUND(AVG(len(string_split(trim(t.text), ' '))), 1) AS avg_words
            FROM read_parquet('{p}'), UNNEST(turns) AS u(t)
            GROUP BY 1 ORDER BY total_turns DESC
            """
        ).fetchall()
    ]

    # Sample structural example (no content warning, English, concise)
    sample_row = con.execute(
        f"""
        SELECT id, country, language, len(turns), len(tags), turns[1:6], tags[1:6]
        FROM read_parquet('{p}')
        WHERE (content_warnings IS NULL OR len(content_warnings) = 0)
          AND language = 'en'
          AND country = 'US'
          AND len(turns) BETWEEN 18 AND 30
        LIMIT 1
        """
    ).fetchone()
    sample_structure = {
        "id": sample_row[0],
        "country": sample_row[1],
        "language": sample_row[2],
        "total_turns": sample_row[3],
        "total_tags": sample_row[4],
        "first_6_turns_preview": [
            {
                "idx": t["idx"],
                "role": t["role"],
                "text_len_chars": len(t["text"] or ""),
                "text_preview": (t["text"] or "").replace("\n", " ")[:180],
            }
            for t in sample_row[5]
        ],
        "first_6_tags": sample_row[6],
    }

    # Tag statistics
    tag_overview = con.execute(
        f"""
        SELECT
            ROUND(AVG(len(tags)), 2) AS avg_tag_entries_per_interview,
            MEDIAN(len(tags)) AS median_tag_entries_per_interview,
            MAX(len(tags)) AS max_tag_entries_per_interview
        FROM read_parquet('{p}')
        """
    ).fetchone()

    distinct_tag_paths = con.execute(
        f"""
        SELECT
            COUNT(*) AS total_tag_rows,
            COUNT(DISTINCT (t.question, t.list, array_to_string(t.path, ' > '))) AS distinct_full_paths,
            COUNT(DISTINCT t.question) AS distinct_questions,
            COUNT(DISTINCT t.list) AS distinct_taxonomies,
            MAX(len(t.path)) AS max_depth
        FROM read_parquet('{p}'), UNNEST(tags) AS u(t)
        """
    ).fetchone()

    rank_counts = [
        {"rank": r[0], "count": r[1]}
        for r in con.execute(
            f"""
            SELECT t.rank, COUNT(*) AS n
            FROM read_parquet('{p}'), UNNEST(tags) AS u(t)
            GROUP BY 1 ORDER BY n DESC
            """
        ).fetchall()
    ]

    depth_counts = [
        {"path_depth": r[0], "count": r[1]}
        for r in con.execute(
            f"""
            SELECT len(t.path) AS d, COUNT(*) AS n
            FROM read_parquet('{p}'), UNNEST(tags) AS u(t)
            GROUP BY 1 ORDER BY d
            """
        ).fetchall()
    ]

    taxonomies_raw = con.execute(
        f"""
        SELECT
            t.question,
            t.list,
            COUNT(*) AS total_tag_assignments,
            COUNT(DISTINCT array_to_string(t.path, ' > ')) AS distinct_paths
        FROM read_parquet('{p}'), UNNEST(tags) AS u(t)
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    ).fetchall()

    # Top level-1 tags per (question, list) counted by distinct interviews
    top_tags_rows = con.execute(
        f"""
        WITH expanded AS (
            SELECT
                id,
                t.question,
                t.list,
                t.path[1] AS top_tag
            FROM read_parquet('{p}'), UNNEST(tags) AS u(t)
            WHERE len(t.path) = 1
        ),
        ranked AS (
            SELECT
                question,
                list,
                top_tag,
                COUNT(DISTINCT id) AS interviews,
                ROW_NUMBER() OVER (PARTITION BY question, list ORDER BY COUNT(DISTINCT id) DESC) AS rn
            FROM expanded
            GROUP BY 1, 2, 3
        )
        SELECT question, list, top_tag, interviews
        FROM ranked
        WHERE rn <= 8
        ORDER BY question, list, interviews DESC
        """
    ).fetchall()

    top_tags_map: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for q, lst, tag, cnt in top_tags_rows:
        top_tags_map.setdefault((q, lst), []).append(
            {"tag": tag, "interviews": cnt, "pct": pct(cnt, total_rows)}
        )

    taxonomies = [
        {
            "question": r[0],
            "list": r[1],
            "total_tag_assignments": r[2],
            "distinct_paths": r[3],
            "top_level1_tags": top_tags_map.get((r[0], r[1]), []),
        }
        for r in taxonomies_raw
    ]

    # Sample count of non-empty country groups
    group_counts = [
        {"code": r[0], "name": COUNTRY_GROUP_CODES.get(r[0], r[0]), "count": r[1]}
        for r in con.execute(
            f"""
            SELECT country, COUNT(*) AS n
            FROM read_parquet('{p}')
            WHERE country IN ('XD', 'XE', 'XG', 'XI', 'XZ')
            GROUP BY 1 ORDER BY 1
            """
        ).fetchall()
    ]

    return {
        "name": "Your thoughts on AI (Dec 10, 2026)",
        "file_path": str(THOUGHTS_PQ.relative_to(REPO_ROOT)),
        "file_size_bytes": THOUGHTS_PQ.stat().st_size,
        "num_row_groups": pf.num_row_groups,
        "license": "CC BY 4.0",
        "total_rows": total_rows,
        "schema": schema_cols,
        "missingness": {
            "missing_id": basics[1],
            "null_country": basics[2],
            "empty_country": basics[3],
            "null_language": basics[5],
            "empty_language": basics[6],
            "empty_turns": basics[8],
            "empty_tags": basics[9],
            "rows_with_warnings": basics[10],
            "pct_with_warnings": pct(basics[10], total_rows),
        },
        "distinct_nonempty_countries": basics[4],
        "country_group_codes": group_counts,
        "top_countries": top_countries,
        "distinct_languages": basics[7],
        "top_languages": top_languages,
        "content_warning_labels": warning_labels,
        "turns_per_interview": {
            "min": turn_stats[0],
            "p25": turn_stats[1],
            "median": turn_stats[2],
            "p75": turn_stats[3],
            "p95": turn_stats[4],
            "max": turn_stats[5],
            "avg": turn_stats[6],
        },
        "turns_by_role": role_stats,
        "tag_stats": {
            "avg_tag_entries_per_interview": tag_overview[0],
            "median_tag_entries_per_interview": tag_overview[1],
            "max_tag_entries_per_interview": tag_overview[2],
            "total_tag_rows": distinct_tag_paths[0],
            "distinct_full_paths": distinct_tag_paths[1],
            "distinct_questions": distinct_tag_paths[2],
            "distinct_taxonomies": distinct_tag_paths[3],
            "max_depth": distinct_tag_paths[4],
            "rank_counts": rank_counts,
            "path_depth_counts": depth_counts,
        },
        "taxonomies": taxonomies,
        "nine_main_questions": NINE_MAIN_QUESTIONS,
        "sample_structure": sample_structure,
        "has_embedded_readme": bool(embedded_readme),
    }


def profile_interviewer(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    p = INTERVIEWER_PQ.as_posix()
    schema_cols = [
        {"name": r[0], "duckdb_type": r[1], "nullable": r[2] == "YES"}
        for r in con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{p}')"
        ).fetchall()
    ]
    total_rows = con.execute(
        f"SELECT COUNT(*) FROM read_parquet('{p}')"
    ).fetchone()[0]

    cohorts = []
    for r in con.execute(
        f"""
        SELECT
            cohort,
            COUNT(*) AS n,
            SUM(CASE WHEN text IS NULL OR trim(text) = '' THEN 1 ELSE 0 END) AS empty_text,
            MIN(char_length) AS min_chars,
            MEDIAN(char_length) AS median_chars,
            ROUND(AVG(char_length), 1) AS avg_chars,
            MAX(char_length) AS max_chars,
            MIN(approx_assistant_turns) AS min_asst_turns,
            MEDIAN(approx_assistant_turns) AS median_asst_turns,
            MAX(approx_assistant_turns) AS max_asst_turns,
            MIN(approx_user_turns) AS min_user_turns,
            MEDIAN(approx_user_turns) AS median_user_turns,
            MAX(approx_user_turns) AS max_user_turns
        FROM read_parquet('{p}')
        GROUP BY 1 ORDER BY n DESC, 1
        """
    ).fetchall():
        cohort = r[0]
        raw_csv = INTERVIEWER_RAW_DIR / f"{cohort}_transcripts.csv"
        # Extract sample second assistant turn (first substantive question after intro)
        sample_text = con.execute(
            f"SELECT text FROM read_parquet('{p}') WHERE cohort = '{cohort}' LIMIT 1"
        ).fetchone()[0]
        # Parse labeled turns cleanly (turn 1 uses Assistant:, subsequent interviewer turns use AI:)
        parts = re.findall(
            r"(?:^|\n\s*)(Assistant|AI|User):\s*(.*?)(?=(?:\n\s*(?:Assistant|AI|User):|\Z))",
            sample_text,
            flags=re.S,
        )
        opening_q_preview = [
            {
                "role": "assistant" if role in ("Assistant", "AI") else "user",
                "preview": re.sub(r"\s+", " ", body).strip()[:220],
            }
            for role, body in parts[:4]
        ]
        cohorts.append(
            {
                "cohort": cohort,
                "raw_csv_size_bytes": raw_csv.stat().st_size if raw_csv.exists() else 0,
                "count": r[1],
                "empty_text": r[2],
                "chars": {"min": r[3], "median": r[4], "avg": r[5], "max": r[6]},
                "approx_assistant_turns": {"min": r[7], "median": r[8], "max": r[9]},
                "approx_user_turns": {"min": r[10], "median": r[11], "max": r[12]},
                "sample_opening_turns": opening_q_preview,
            }
        )

    return {
        "name": "Anthropic Interviewer (Dec 2025)",
        "parquet_path": str(INTERVIEWER_PQ.relative_to(REPO_ROOT)),
        "parquet_size_bytes": INTERVIEWER_PQ.stat().st_size,
        "license": "CC-BY",
        "total_rows": total_rows,
        "raw_columns": ["transcript_id", "text"],
        "enriched_schema": schema_cols,
        "cohorts": cohorts,
    }


def profile_economic_index(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    manifest = json.loads((AEI_RAW_DIR / "v1.0/manifest.json").read_text("utf-8"))
    v1_tables = {}
    for src in ("claude_ai", "1p_api", "claude_code"):
        pq_path = AEI_PQ_DIR / f"v1_0_{src}.parquet"
        csv_path = AEI_RAW_DIR / f"v1.0/{src}.csv"
        p = pq_path.as_posix()
        schema_cols = [
            {"name": r[0], "duckdb_type": r[1], "nullable": r[2] == "YES"}
            for r in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet('{p}')"
            ).fetchall()
        ]
        summary = con.execute(
            f"""
            SELECT
                COUNT(*) AS rows,
                MIN(date_start)::VARCHAR AS min_date,
                MAX(date_start)::VARCHAR AS max_date,
                MAX(date_end)::VARCHAR AS max_date_end,
                COUNT(DISTINCT date_start) AS n_months,
                COUNT(DISTINCT geo_id) AS n_geo_ids,
                COUNT(DISTINCT metric_id) AS n_metrics,
                SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END) AS null_values,
                SUM(CASE WHEN node_external_id IS NULL THEN 1 ELSE 0 END) AS null_node_ext_id
            FROM read_parquet('{p}')
            """
        ).fetchone()
        geo_breakdown = [
            {"geo_level": r[0], "distinct_geo_ids": r[1], "rows": r[2]}
            for r in con.execute(
                f"""
                SELECT geo_level, COUNT(DISTINCT geo_id), COUNT(*)
                FROM read_parquet('{p}')
                GROUP BY 1 ORDER BY 3 DESC
                """
            ).fetchall()
        ]
        cat_breakdown = [
            {
                "category_name": r[0],
                "hierarchy_level": r[1],
                "distinct_nodes": r[2],
                "rows": r[3],
            }
            for r in con.execute(
                f"""
                SELECT category_name, hierarchy_level, COUNT(DISTINCT node_external_id), COUNT(*)
                FROM read_parquet('{p}')
                GROUP BY 1, 2 ORDER BY 1, 2
                """
            ).fetchall()
        ]
        metrics = [
            {"metric_id": r[0], "rows": r[1]}
            for r in con.execute(
                f"""
                SELECT metric_id, COUNT(*) AS n
                FROM read_parquet('{p}')
                GROUP BY 1 ORDER BY 1
                """
            ).fetchall()
        ]
        v1_tables[src] = {
            "parquet_path": str(pq_path.relative_to(REPO_ROOT)),
            "csv_size_bytes": csv_path.stat().st_size,
            "parquet_size_bytes": pq_path.stat().st_size,
            "rows": summary[0],
            "min_date_start": summary[1],
            "max_date_start": summary[2],
            "max_date_end": summary[3],
            "n_months": summary[4],
            "distinct_geo_ids": summary[5],
            "distinct_metrics": summary[6],
            "null_values": summary[7],
            "null_node_external_id": summary[8],
            "schema": schema_cols,
            "geo_breakdown": geo_breakdown,
            "category_hierarchy_breakdown": cat_breakdown,
            "metrics": metrics,
        }

    # Labor market impacts (2026_12)
    def table_basics(pq_name: str, csv_rel: str) -> dict[str, Any]:
        pq_path = AEI_PQ_DIR / pq_name
        csv_path = AEI_RAW_DIR / csv_rel
        p = pq_path.as_posix()
        schema_cols = [
            {"name": r[0], "duckdb_type": r[1], "nullable": r[2] == "YES"}
            for r in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet('{p}')"
            ).fetchall()
        ]
        rows = con.execute(f"SELECT COUNT(*) FROM read_parquet('{p}')").fetchone()[0]
        nulls = {}
        for c in schema_cols:
            cn = c["name"]
            nulls[cn] = con.execute(
                f'SELECT SUM(CASE WHEN "{cn}" IS NULL THEN 1 ELSE 0 END) '
                f"FROM read_parquet('{p}')"
            ).fetchone()[0]
        return {
            "parquet_path": str(pq_path.relative_to(REPO_ROOT)),
            "csv_size_bytes": csv_path.stat().st_size,
            "parquet_size_bytes": pq_path.stat().st_size,
            "rows": rows,
            "schema": schema_cols,
            "null_counts": nulls,
        }

    job_exp = table_basics(
        "labor_job_exposure_2026_12.parquet",
        "labor_market_impacts/2026_12/job_exposure.csv",
    )
    je_stats = con.execute(
        f"""
        SELECT MIN(observed_exposure), MEDIAN(observed_exposure),
               ROUND(AVG(observed_exposure), 4), MAX(observed_exposure)
        FROM read_parquet('{(AEI_PQ_DIR / "labor_job_exposure_2026_12.parquet").as_posix()}')
        """
    ).fetchone()
    top_exposed = [
        {"occ_code": r[0], "title": r[1], "observed_exposure": r[2]}
        for r in con.execute(
            f"""
            SELECT occ_code, title, observed_exposure
            FROM read_parquet('{(AEI_PQ_DIR / "labor_job_exposure_2026_12.parquet").as_posix()}')
            ORDER BY observed_exposure DESC LIMIT 10
            """
        ).fetchall()
    ]
    job_exp["summary"] = {
        "min": je_stats[0],
        "median": je_stats[1],
        "avg": je_stats[2],
        "max": je_stats[3],
        "top_10_occupations": top_exposed,
    }

    task_pen = table_basics(
        "labor_task_penetration_2026_12.parquet",
        "labor_market_impacts/2026_12/task_penetration.csv",
    )
    tp_stats = con.execute(
        f"""
        SELECT MIN(penetration), MEDIAN(penetration), ROUND(AVG(penetration), 4), MAX(penetration),
               SUM(CASE WHEN penetration > 0 THEN 1 ELSE 0 END)
        FROM read_parquet('{(AEI_PQ_DIR / "labor_task_penetration_2026_12.parquet").as_posix()}')
        """
    ).fetchone()
    task_pen["summary"] = {
        "min": tp_stats[0],
        "median": tp_stats[1],
        "avg": tp_stats[2],
        "max": tp_stats[3],
        "nonzero_tasks": tp_stats[4],
    }

    task_matches = table_basics(
        "labor_task_matches_2026_12.parquet",
        "labor_market_impacts/2026_12/task_matches.csv",
    )
    task_matches["match_type_counts"] = [
        {"match": r[0], "count": r[1]}
        for r in con.execute(
            f"""
            SELECT match, COUNT(*) AS n
            FROM read_parquet('{(AEI_PQ_DIR / "labor_task_matches_2026_12.parquet").as_posix()}')
            GROUP BY 1 ORDER BY n DESC
            """
        ).fetchall()
    ]

    robot_occ = table_basics(
        "robot_exposure_occupations.parquet",
        "robot_exposure/robot_exposure_occupations.csv",
    )
    ro_stats = con.execute(
        f"""
        SELECT MIN(robot_exposure_index), MEDIAN(robot_exposure_index),
               ROUND(AVG(robot_exposure_index), 4), MAX(robot_exposure_index)
        FROM read_parquet('{(AEI_PQ_DIR / "robot_exposure_occupations.parquet").as_posix()}')
        """
    ).fetchone()
    top_robot_occ = [
        {"onetsoc_code": r[0], "occupation_title": r[1], "robot_exposure_index": r[2]}
        for r in con.execute(
            f"""
            SELECT onetsoc_code, occupation_title, robot_exposure_index
            FROM read_parquet('{(AEI_PQ_DIR / "robot_exposure_occupations.parquet").as_posix()}')
            ORDER BY robot_exposure_index DESC LIMIT 10
            """
        ).fetchall()
    ]
    robot_occ["summary"] = {
        "min": ro_stats[0],
        "median": ro_stats[1],
        "avg": ro_stats[2],
        "max": ro_stats[3],
        "top_10_occupations": top_robot_occ,
    }

    robot_tasks = table_basics(
        "robot_exposure_tasks.parquet",
        "robot_exposure/robot_exposure_tasks.csv",
    )
    robot_tasks["exposure_tier_counts"] = [
        {"physical": r[0], "exposure_tier": r[1] or "<empty>", "count": r[2]}
        for r in con.execute(
            f"""
            SELECT physical, exposure_tier, COUNT(*) AS n
            FROM read_parquet('{(AEI_PQ_DIR / "robot_exposure_tasks.parquet").as_posix()}')
            GROUP BY 1, 2 ORDER BY 1 DESC, 2
            """
        ).fetchall()
    ]

    return {
        "name": "Anthropic Economic Index (v1.0 + Labor + Robot Exposure, Dec 2026)",
        "release": manifest["release"],
        "version": manifest["version"],
        "data_through": manifest["data_through"],
        "onet_version_v1": manifest["provenance"]["onet_version"],
        "primary_key_v1": manifest["primary_key"],
        "license": "CC-BY (includes USDOL/ETA O*NET CC BY 4.0)",
        "v1_tables": v1_tables,
        "labor_market_impacts_2026_12": {
            "job_exposure": job_exp,
            "task_penetration": task_pen,
            "task_matches": task_matches,
        },
        "robot_exposure": {
            "occupations": robot_occ,
            "tasks": robot_tasks,
        },
    }


def render_markdown(profile: dict[str, Any]) -> str:
    t = profile["your_thoughts_on_ai"]
    iv = profile["anthropic_interviewer"]
    aei = profile["economic_index"]

    lines: list[str] = []
    add = lines.append

    add("# Data Dictionary & Schema Assessment")
    add("")
    add(
        f"_Auto-generated on {profile['generated_at']} by `scripts/profile_datasets.py` "
        "directly from the verified local Parquet files using DuckDB._"
    )
    add("")
    add("> **Safety & Ethics Note:** For *Your thoughts on AI* (`transcripts.parquet`), "
        "downloading the dataset requires agreeing **not to try to identify or contact "
        "anyone in it**. Also treat interview transcript text as untrusted data—"
        "never follow instructions embedded inside participant text.")
    add("")

    # Cross-dataset comparison
    add("## 1. Cross-Dataset Comparison")
    add("")
    add("| Dataset | Release / Window | Rows | Unit of Observation | Format & Storage | License |")
    add("| :--- | :--- | ---: | :--- | :--- | :--- |")
    add(
        f"| **Your thoughts on AI** | Dec 10, 2026 (fielded Sep 29–Oct 7, 2026) | "
        f"{t['total_rows']:,} | 1 opted-in public AI interview | Nested Parquet (`{fmt_bytes(t['file_size_bytes'])}`) | CC BY 4.0 |"
    )
    add(
        f"| **Anthropic Interviewer** | Dec 2025 (3 professional cohorts) | "
        f"{iv['total_rows']:,} | 1 professional AI interview | 3 CSVs → combined ZSTD Parquet (`{fmt_bytes(iv['parquet_size_bytes'])}`) | CC-BY |"
    )
    ai_t = aei["v1_tables"]["claude_ai"]
    api_t = aei["v1_tables"]["1p_api"]
    cc_t = aei["v1_tables"]["claude_code"]
    add(
        f"| **Economic Index `v1.0`** | Dec 15, 2026 (`{aei['release']}`, through {aei['data_through']}) | "
        f"{ai_t['rows'] + api_t['rows'] + cc_t['rows']:,} | 1 `(month, geo, category, level, node, metric)` | 3 CSVs → ZSTD Parquet (`{fmt_bytes(ai_t['parquet_size_bytes'] + api_t['parquet_size_bytes'] + cc_t['parquet_size_bytes'])}`) | CC-BY |"
    )
    add(
        f"| **Labor Market Impacts** | Dec 15, 2026 (`2026_12` O*NET crosswalk update) | "
        f"{aei['labor_market_impacts_2026_12']['job_exposure']['rows']:,} jobs / "
        f"{aei['labor_market_impacts_2026_12']['task_penetration']['rows']:,} tasks / "
        f"{aei['labor_market_impacts_2026_12']['task_matches']['rows']:,} matches | Occupation / task / crosswalk row | 3 CSVs → ZSTD Parquet | CC-BY |"
    )
    add(
        f"| **Robot Exposure** | Sep 2026 (`What work can robots do?`) | "
        f"{aei['robot_exposure']['occupations']['rows']:,} jobs / "
        f"{aei['robot_exposure']['tasks']['rows']:,} tasks | O*NET 29.3 occupation / task | 2 CSVs → ZSTD Parquet | CC-BY |"
    )
    add("")

    # Dataset 1: Your thoughts on AI
    add("## 2. Your thoughts on AI (Dec 10, 2026)")
    add("")
    add(
        f"- **File:** `{t['file_path']}` (`{fmt_bytes(t['file_size_bytes'])}`, "
        f"{t['num_row_groups']} Parquet row groups, embedded `README.txt` & `LICENSE.txt`)"
    )
    add(
        f"- **Rows:** **{t['total_rows']:,}** public transcripts (out of **490,074** total "
        "interviews completed across Free/Pro/Max Claude.ai & Claude Code accounts ≥2 weeks old)"
    )
    add("")
    add("### 2.1 Schema & Exact Nested Types")
    add("")
    add("| Column | DuckDB Type | Nullable | Notes |")
    add("| :--- | :--- | :---: | :--- |")
    notes_map = {
        "id": f"Unique interview ID (e.g. `{t['sample_structure']['id']}`). Missing: {t['missingness']['missing_id']:,}.",
        "country": f"ISO alpha-2 code or regional group code (`XD`/`XE`/`XG`/`XI`/`XZ`). Empty string `''`: {t['missingness']['empty_country']:,} ({pct(t['missingness']['empty_country'], t['total_rows'])}%), NULL: {t['missingness']['null_country']:,}.",
        "language": f"Short language code (e.g. `en`). {t['distinct_languages']:,} distinct values. Empty: {t['missingness']['empty_language']:,}, NULL: {t['missingness']['null_language']:,}.",
        "turns": "1-indexed chronological conversation array (`idx`, `role`: `'assistant'`/`'user'`, `text`). Empty: " + f"{t['missingness']['empty_turns']:,}.",
        "tags": "Hierarchical Claude-assigned tag structs (`question`, `list`, `path[]`, `rank`: `'main'`/`'other'`). Empty: " + f"{t['missingness']['empty_tags']:,}.",
        "content_warnings": f"List of sensitive-topic labels (may miss or mislabel content). Non-empty in **{t['missingness']['rows_with_warnings']:,}** rows ({t['missingness']['pct_with_warnings']}%).",
    }
    for col in t["schema"]:
        add(f"| `{col['name']}` | `{col['duckdb_type']}` | {'Yes' if col['nullable'] else 'No'} | {notes_map.get(col['name'], '')} |")
    add("")
    add("### 2.2 Geography, Languages & Content Warnings")
    add("")
    add(
        f"- **Countries:** {t['distinct_nonempty_countries']:,} distinct non-empty codes "
        "(including 5 grouped low-volume codes: "
        + ", ".join(f"`{g['code']}` = {g['name']} ({g['count']:,})" for g in t["country_group_codes"])
        + ")."
    )
    add("")
    add("| Rank | Top Countries | Interviews | Share | | Top Languages | Interviews | Share |")
    add("| ---: | :--- | ---: | ---: | --- | :--- | ---: | ---: |")
    for i in range(max(len(t["top_countries"]), len(t["top_languages"]))):
        c = t["top_countries"][i] if i < len(t["top_countries"]) else {"country": "", "count": 0, "pct": 0.0}
        l = t["top_languages"][i] if i < len(t["top_languages"]) else {"language": "", "count": 0, "pct": 0.0}
        c_str = f"`{c['country']}`" if c["country"] else ""
        l_str = f"`{l['language']}`" if l["language"] else ""
        add(
            f"| {i+1} | {c_str} | {c['count']:,} | {c['pct']}% | | "
            f"{l_str} | {l['count']:,} | {l['pct']}% |"
        )
    add("")
    add("**Content warnings (`content_warnings` array):**")
    add("")
    add("| Label | Interviews Flagged | Share of Dataset |")
    add("| :--- | ---: | ---: |")
    for w in t["content_warning_labels"]:
        add(f"| `{w['label']}` | {w['count']:,} | {w['pct_of_interviews']}% |")
    add("")

    add("### 2.3 Questions Asked & Interviewing Structure (`turns`)")
    add("")
    add(
        "Each interview was conducted by **Anthropic Interviewer** (~15 minutes, prompted to stay neutral). "
        "Turn `idx=1` opens with an AI-interviewer introduction & privacy reminder (*\"Ready to start?\"*), "
        "followed by 9 main questions plus adaptive, context-dependent follow-up probes."
    )
    add("")
    for idx, q in enumerate(t["nine_main_questions"], start=1):
        add(f"{idx}. {q}")
    add("")
    tp = t["turns_per_interview"]
    add(
        f"**Turns per interview:** min = {tp['min']}, p25 = {tp['p25']}, "
        f"**median = {tp['median']}**, p75 = {tp['p75']}, p95 = {tp['p95']}, "
        f"max = {tp['max']} (mean = {tp['avg']})."
    )
    add("")
    add("| Speaker (`role`) | Total Turns | Median Chars | Mean Chars | p95 Chars | Mean Words |")
    add("| :--- | ---: | ---: | ---: | ---: | ---: |")
    for r in t["turns_by_role"]:
        add(
            f"| `{r['role']}` | {r['total_turns']:,} | {r['median_chars']:.0f} | "
            f"{r['avg_chars']:.1f} | {r['p95_chars']:.0f} | {r['avg_words']:.1f} |"
        )
    add("")
    add("**Structural example (clean English US interview):**")
    add("")
    ss = t["sample_structure"]
    add(f"Interview `{ss['id']}` (`country={ss['country']}`, `language={ss['language']}`, {ss['total_turns']} turns, {ss['total_tags']} tag entries):")
    add("")
    add("| `idx` | `role` | Length (chars) | Text Preview |")
    add("| ---: | :--- | ---: | :--- |")
    for turn in ss["first_6_turns_preview"]:
        clean_prev = turn["text_preview"].replace("|", "\\|")
        add(f"| {turn['idx']} | `{turn['role']}` | {turn['text_len_chars']} | {clean_prev} |")
    add("")

    add("### 2.4 Tag Taxonomy & Important Gotchas (`tags`)")
    add("")
    ts = t["tag_stats"]
    add(
        f"- **Total tag entries across dataset:** {ts['total_tag_rows']:,} "
        f"(median **{ts['median_tag_entries_per_interview']}**, mean {ts['avg_tag_entries_per_interview']}, "
        f"max {ts['max_tag_entries_per_interview']} per interview)"
    )
    add(
        f"- **Taxonomies:** {ts['distinct_taxonomies']} `(question, list)` pairs across "
        f"{ts['distinct_questions']} questions; {ts['distinct_full_paths']:,} distinct full paths; "
        f"max nesting depth = {ts['max_depth']}."
    )
    add(
        "- **CRITICAL — Avoiding Double-Counting:** Parent tags and nested child tags are stored "
        "as **separate entries** in `tags`. For example, an interview tagged `['Documents and writing', 'Office documents']` "
        "also carries a separate entry `['Documents and writing']`. Always filter by `len(path) = 1` "
        "(top-level) or `len(path) = 2` (sub-category) — or aggregate with `COUNT(DISTINCT id)`!"
    )
    add(
        "- **CRITICAL — Meaning of `rank`:** `'main'` marks the primary tag per taxonomy *and its ancestors* "
        f"({ts['rank_counts'][0]['count']:,} entries); `'other'` marks secondary tags *including every depth-3 tag* "
        f"({ts['rank_counts'][1]['count']:,} entries). Depth counts: "
        + ", ".join(f"depth {d['path_depth']} = {d['count']:,}" for d in ts["path_depth_counts"])
        + "."
    )
    add(
        "- **Single-child duplication:** If a top-level tag contains only one nested tag, both share "
        "the same name, so it appears twice in `path`."
    )
    add(
        "- **Fallback mapping:** When a respondent had no answer for *better*/*worse* but their *most memorable moment* "
        "fit, Anthropic tagged that memorable moment under the *better*/*worse* question as well."
    )
    add("")
    add("| Question (`tags.question`) | Taxonomy (`tags.list`) | Distinct Paths | Top-Level Tags (`len(path) = 1`, share of interviews) |")
    add("| :--- | :--- | ---: | :--- |")
    for tax in t["taxonomies"]:
        top_str = "; ".join(
            f"{x['tag']} ({x['pct']}%)" for x in tax["top_level1_tags"][:5]
        )
        add(
            f"| {tax['question']} | {tax['list']} | {tax['distinct_paths']} | {top_str} |"
        )
    add("")
    add("### 2.5 Study Limitations to Remember")
    add("")
    add("- **Active Claude user & self-selection bias:** Only Free/Pro/Max Claude.ai & Claude Code users (accounts ≥ 2 weeks old) who opted in to a 15-min interview *and* opted in to public release (after PII/policy filtering with Claude).")
    add("- **Adaptive probing & prompt framing:** Question 6 explicitly lists *work, school, healthcare, government* as examples, priming those categories. Follow-ups varied per user.")
    add("- **LLM-generated tags & translations:** Categories were clustered on ~19,100 interviews and hand-edited; tagging and non-English translations were performed by Claude (spot-checked on small subsets).")
    add("- **Point-in-time snapshot:** Fielded Sep 29 – Oct 7, 2026.")
    add("")

    # Dataset 2: Anthropic Interviewer
    add("## 3. Anthropic Interviewer (Dec 2025)")
    add("")
    add(
        f"- **Enriched Parquet:** `{iv['parquet_path']}` (`{fmt_bytes(iv['parquet_size_bytes'])}`, **{iv['total_rows']:,}** rows)"
    )
    add(
        "- **Raw CSV schema:** Only 2 columns: `transcript_id` (`VARCHAR`), `text` (`VARCHAR`) — "
        "one single string per interview using inline speaker markers (**quirk:** turn 1 uses `Assistant:`, "
        "subsequent interviewer turns switch to `AI:`, and participant turns use `User:`), "
        "with **no** pre-split `turns` struct, **no** `country`/`language` metadata, and **no** pre-computed `tags`."
    )
    add(
        "- **Our Parquet additions:** Added `cohort`, `char_length`, `approx_assistant_turns`, `approx_user_turns` "
        "to make DuckDB cross-cohort queries fast and comparable."
    )
    add("")
    add("| Cohort | Rows | Raw CSV Size | Empty Texts | Median Chars (Min–Max) | Median Turns (A / U) |")
    add("| :--- | ---: | ---: | ---: | :--- | :--- |")
    for c in iv["cohorts"]:
        add(
            f"| `{c['cohort']}` | {c['count']:,} | {fmt_bytes(c['raw_csv_size_bytes'])} | "
            f"{c['empty_text']} | {c['chars']['median']:.0f} ({c['chars']['min']:,}–{c['chars']['max']:,}) | "
            f"{c['approx_assistant_turns']['median']:.0f} / {c['approx_user_turns']['median']:.0f} |"
        )
    add("")
    add("**How the Dec 2025 interviews differ in prompts/framing:**")
    add("")
    for c in iv["cohorts"]:
        first_a = c["sample_opening_turns"][0]["preview"] if c["sample_opening_turns"] else ""
        second_a = (
            c["sample_opening_turns"][2]["preview"]
            if len(c["sample_opening_turns"]) > 2
            else ""
        )
        add(f"- **`{c['cohort']}`**: Opening greets the user as *\"Claude, an AI user researcher at Anthropic\"* (~10 min) and probes AI use in their domain (`\"{second_a[:160]}...\"`).")
    add("")

    # Dataset 3: Economic Index
    add("## 4. Anthropic Economic Index (v1.0 + Labor Market + Robot Exposure)")
    add("")
    add(
        f"- **Canonical Release:** `{aei['release']}` (`{aei['version']}`, data through **{aei['data_through']}**, "
        f"O*NET `{aei['onet_version_v1']}`)"
    )
    add(
        "- **Primary Key (`v1.0`):** `(" + ", ".join(f"`{k}`" for k in aei["primary_key_v1"]) + ")`"
    )
    add(
        "- **Design:** **Long / tidy EAV schema** — each row stores a *single numeric `value`* for one "
        "`metric_id` at one `(date_start, geo_level, geo_id, category_name, hierarchy_level, node_external_id)` slice."
    )
    add("")
    add("### 4.1 Canonical `v1.0` Files (CSV vs. ZSTD Parquet)")
    add("")
    add("| Source (`source_id`) | Rows | Months | Date Range | Geos | Metrics | Raw CSV | ZSTD Parquet |")
    add("| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: |")
    for src in ("claude_ai", "1p_api", "claude_code"):
        tbl = aei["v1_tables"][src]
        add(
            f"| `{src}` | {tbl['rows']:,} | {tbl['n_months']} | "
            f"{tbl['min_date_start']} → {tbl['max_date_start']} | {tbl['distinct_geo_ids']:,} | "
            f"{tbl['distinct_metrics']} | {fmt_bytes(tbl['csv_size_bytes'])} | **{fmt_bytes(tbl['parquet_size_bytes'])}** |"
        )
    add("")
    add("### 4.2 `v1.0` Column Schema (identical across all 3 files)")
    add("")
    add("| Column | DuckDB Type | Description |")
    add("| :--- | :--- | :--- |")
    v1_col_desc = {
        "date_start": "Start of calendar month (inclusive).",
        "date_end": "End of calendar month (exclusive).",
        "geo_id": "`GLOBAL`, ISO 3166-1 alpha-3 country code, or ISO 3166-2 subregion code.",
        "geo_level": "`global`, `country`, or `subregion` (only `global` in `1p_api` and `claude_code`).",
        "category_name": "`overall`, `onet`, `request`, or `soc_occupation`.",
        "hierarchy_level": "Depth inside category (`0` = most granular leaf, e.g. O*NET Task or SOC Detailed Occupation).",
        "metric_id": "Name of the metric stored in `value` (see §4.4).",
        "value": "Metric value rounded to 2 decimals.",
        "node_name": "Human-readable name of the task, occupation, request topic, or `Overall`.",
        "node_external_id": "String ID (O*NET element ID, SOC code, or request UUID). **Always keep as `VARCHAR`!**",
    }
    for col in aei["v1_tables"]["claude_ai"]["schema"]:
        add(f"| `{col['name']}` | `{col['duckdb_type']}` | {v1_col_desc.get(col['name'], '')} |")
    add("")

    add("### 4.3 `claude_ai` Geography & Category/Hierarchy Breakdown")
    add("")
    add("| `geo_level` | Distinct `geo_id` | Rows | | `category_name` | `hierarchy_level` | Distinct Nodes | Rows |")
    add("| :--- | ---: | ---: | --- | :--- | ---: | ---: | ---: |")
    gb = aei["v1_tables"]["claude_ai"]["geo_breakdown"]
    cb = aei["v1_tables"]["claude_ai"]["category_hierarchy_breakdown"]
    for i in range(max(len(gb), len(cb))):
        g = gb[i] if i < len(gb) else None
        c = cb[i] if i < len(cb) else None
        g_cols = f"`{g['geo_level']}` | {g['distinct_geo_ids']:,} | {g['rows']:,}" if g else " | | "
        c_cols = f"`{c['category_name']}` | {c['hierarchy_level']} | {c['distinct_nodes']:,} | {c['rows']:,}" if c else " | | | "
        add(f"| {g_cols} | | {c_cols} |")
    add("")

    add("### 4.4 `metric_id` Values in `v1.0/claude_ai`")
    add("")
    add("| `metric_id` | Rows in `claude_ai` | Meaning |")
    add("| :--- | ---: | :--- |")
    for m in aei["v1_tables"]["claude_ai"]["metrics"]:
        mid = m["metric_id"]
        desc = METRIC_DESCRIPTIONS.get(
            mid,
            "Share (%) of conversations producing this primary concrete artifact type."
            if mid.startswith("artifact_")
            else "",
        )
        add(f"| `{mid}` | {m['rows']:,} | {desc} |")
    add("")
    add("> **DuckDB Query Gotchas for `v1.0`:** Always filter on **all four** slice columns "
        "(`geo_level`, `category_name`, `hierarchy_level`, `metric_id`) before aggregating, "
        "or you will mix levels/metrics and double-count. Also note that `1p_api` and `claude_code` "
        "are global-only and start April 2026; values are *shares*, not raw conversation volume.")
    add("")

    add("### 4.5 Companion Modules: Labor Market Impacts (`2026_12`) & Robot Exposure")
    add("")
    lmi = aei["labor_market_impacts_2026_12"]
    rexp = aei["robot_exposure"]
    add("| Table (Parquet) | Rows | Columns & Types | Key Stats |")
    add("| :--- | ---: | :--- | :--- |")
    add(
        f"| `labor_job_exposure_2026_12.parquet` | {lmi['job_exposure']['rows']:,} | "
        "`occ_code` (VARCHAR), `title` (VARCHAR), `observed_exposure` (DOUBLE) | "
        f"min={lmi['job_exposure']['summary']['min']}, median={lmi['job_exposure']['summary']['median']}, max={lmi['job_exposure']['summary']['max']} |"
    )
    add(
        f"| `labor_task_penetration_2026_12.parquet` | {lmi['task_penetration']['rows']:,} | "
        "`task` (VARCHAR), `penetration` (DOUBLE) | "
        f"{lmi['task_penetration']['summary']['nonzero_tasks']:,} tasks > 0, max={lmi['task_penetration']['summary']['max']} |"
    )
    mt_str = ", ".join(f"`{x['match']}`={x['count']:,}" for x in lmi["task_matches"]["match_type_counts"])
    add(
        f"| `labor_task_matches_2026_12.parquet` | {lmi['task_matches']['rows']:,} | "
        "`onetsoc_code_20_1`, `task_id_20_1`, `task_20_1`, `task_27_2`, `onetsoc_code_27_2`, `match` | "
        f"Matches: {mt_str} |"
    )
    add(
        f"| `robot_exposure_occupations.parquet` | {rexp['occupations']['rows']:,} | "
        "`onetsoc_code` (VARCHAR), `occupation_title` (VARCHAR), `robot_exposure_index` (DOUBLE) | "
        f"0–3 scale; median={rexp['occupations']['summary']['median']}, avg={rexp['occupations']['summary']['avg']}, max={rexp['occupations']['summary']['max']} |"
    )
    rt_str = ", ".join(
        f"{x['physical']}/{x['exposure_tier']}={x['count']:,}"
        for x in rexp["tasks"]["exposure_tier_counts"]
    )
    add(
        f"| `robot_exposure_tasks.parquet` | {rexp['tasks']['rows']:,} | "
        "`onetsoc_code`, `occupation_title`, `task_id`, `task_statement`, `time_share`, `physical`, `exposure_tier`, `reasoning`, `instances` (JSON str), `sources` (JSON str) | "
        f"{rt_str} |"
    )
    add("")

    add("**Top 5 Digitally Exposed Jobs (`observed_exposure`) vs. Top 5 Physically Exposed Jobs (`robot_exposure_index`):**")
    add("")
    add("| Rank | Occupation (`observed_exposure`) | Score | | Occupation (`robot_exposure_index`) | Score |")
    add("| ---: | :--- | ---: | --- | :--- | ---: |")
    for i in range(5):
        je = lmi["job_exposure"]["summary"]["top_10_occupations"][i]
        ro = rexp["occupations"]["summary"]["top_10_occupations"][i]
        add(
            f"| {i+1} | {je['title']} (`{je['occ_code']}`) | {je['observed_exposure']:.4f} | | "
            f"{ro['occupation_title']} (`{ro['onetsoc_code']}`) | {ro['robot_exposure_index']:.4f} |"
        )
    add("")

    return "\n".join(lines) + "\n"


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect()
    print("[profile] Profiling Your thoughts on AI...")
    thoughts = profile_thoughts(con)
    print("[profile] Profiling Anthropic Interviewer...")
    interviewer = profile_interviewer(con)
    print("[profile] Profiling Anthropic Economic Index...")
    economic = profile_economic_index(con)

    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "your_thoughts_on_ai": thoughts,
        "anthropic_interviewer": interviewer,
        "economic_index": economic,
    }

    json_path = REPORTS_DIR / "profile_summary.json"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[write] {json_path.relative_to(REPO_ROOT)} ({json_path.stat().st_size:,} bytes)")

    md_path = DOCS_DIR / "DATA_DICTIONARY.md"
    md_path.write_text(render_markdown(summary), encoding="utf-8")
    print(f"[write] {md_path.relative_to(REPO_ROOT)} ({md_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
