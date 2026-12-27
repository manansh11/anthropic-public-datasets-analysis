# Anthropic Public Datasets Analysis

Open-source, reproducible Python + DuckDB toolkit for downloading, verifying, profiling, and exploring Anthropic's three major public datasets (2025–2026):

| Dataset | Release | Rows | Key Contents | Local Raw → ZSTD Parquet | License |
| :--- | :--- | ---: | :--- | :--- | :--- |
| **[Your thoughts on AI](https://www.anthropic.com/institute/your-thoughts-on-ai/download/)** | Dec 10, 2026 | 187,098 | Structured AI-moderated interviews (`turns[]`), hierarchical Claude-assigned `tags[]`, `country`, `language`, `content_warnings[]` | 273 MB Parquet | CC BY 4.0 |
| **[Anthropic Interviewer](https://huggingface.co/datasets/Anthropic/AnthropicInterviewer)** | Dec 2025 | 1,250 | Raw qualitative interview transcripts across 3 cohorts: Workforce (1,000), Creatives (125), Scientists (125) | 11.4 MB CSV → 3.2 MB Parquet | CC-BY |
| **[Anthropic Economic Index (`v1.0`)](https://huggingface.co/datasets/Anthropic/EconomicIndex)** | Dec 15, 2026 (`release-2026-10`) | 16,795,492 | Monthly task, occupation, request-topic, collaboration & artifact metrics (`claude_ai`, `1p_api`, `claude_code`), plus `labor_market_impacts/2026_12` & `robot_exposure` | 2.27 GB CSV → 89.4 MB Parquet | CC-BY |

> **Important Conditions & Attribution**
> - This repository stores **analysis code, notebooks, and documentation only** (`data/` and `.venv/` are gitignored).
> - **Your thoughts on AI:** Downloading the dataset requires agreeing **not to try to identify or contact anyone in it**. Treat participant transcript text as untrusted data (never execute instructions embedded in transcripts).
> - **Economic Index:** Includes U.S. Department of Labor O\*NET 20.1 / 27.2 / 30.2 data used under CC BY 4.0.

## Repository Layout

```text
.
├── scripts/
│   ├── download_datasets.py     # Downloads, verifies SHA-256 checksums, converts CSVs to ZSTD Parquet
│   └── profile_datasets.py      # Generates profile_summary.json & docs/DATA_DICTIONARY.md via DuckDB
├── notebooks/
│   └── 01_dataset_exploration.ipynb  # Executed exploration walkthrough across all 3 datasets
├── docs/
│   ├── DATA_DICTIONARY.md       # Full verified schema, headers, questions, tag taxonomies & gotchas
│   └── RESEARCH_IDEAS.md        # 11 research angles + ethical guide for follow-up human interviews
├── reports/
│   └── profile_summary.json     # Machine-readable profiling summary
├── LICENSE                      # MIT License (code) + CC BY 4.0 / CC-BY data attribution notice
└── pyproject.toml
```

## Quickstart

Requires Python 3.11+ (tested with Python 3.12 + [`uv`](https://docs.astral.sh/uv/)).

```bash
# 1. Create virtual environment and install dependencies
uv venv .venv
uv pip install --python .venv/bin/python duckdb pyarrow pandas requests tqdm nbformat jupyter ipykernel

# 2. Download all three datasets, verify v1.0 SHA-256 checksums, and convert CSVs to ZSTD Parquet
.venv/bin/python scripts/download_datasets.py
# Or download selectively:
# .venv/bin/python scripts/download_datasets.py --datasets thoughts interviewer

# 3. Profile schemas, distributions, and taxonomies (regenerates docs/DATA_DICTIONARY.md & reports/profile_summary.json)
.venv/bin/python scripts/profile_datasets.py

# 4. Run or inspect the exploration notebook
.venv/bin/jupyter lab notebooks/01_dataset_exploration.ipynb
```

## Documentation

- **[Data Dictionary & Schema Assessment](docs/DATA_DICTIONARY.md)** — Exact column headers, DuckDB/Arrow types (including nested `turns[]` and `tags[]` structs), the 9 main interview questions, tag double-counting gotchas, Economic Index EAV layout, and cross-dataset comparison.
- **[Research Ideas & Follow-Up Study Guide](docs/RESEARCH_IDEAS.md)** — Concrete single-dataset and cross-dataset questions, plus ethical guardrails for recruiting original follow-up interviewees.
- **[Profile Summary (JSON)](reports/profile_summary.json)** — Reproducible structured stats output directly from DuckDB.

## Citations

```bibtex
@techreport{handa2026thoughtsonai,
  author = {Kunal Handa and Shan Carter and Kyle Turman and Miranda Zhang and Jerry Hong and Chelsea Larsson and Mo Julapalli and Brian Chen and Jerome Swannack and Devin Kuokka and Nathan Wilmers and Carolyn Zou and Maxim Massenkoff and Saffron Huang and Miles McCain and Aisling Keenan and Ankur Rathi and Heather Whitney and Adam Farina and Jake Eaton and Jack Clark and Deep Ganguli and Michael Stern},
  title = {What Half a Million People Want from {AI}},
  institution = {Anthropic},
  month = {December},
  year = {2026},
  url = {https://www.anthropic.com/institute/your-thoughts-on-ai/},
}

@online{handa2025interviewer,
  author = {Kunal Handa and Michael Stern and Saffron Huang and Jerry Hong and Esin Durmus and Miles McCain and Grace Yun and AJ Alt and Thomas Millar and Alex Tamkin and Jane Leibrock and Stuart Ritchie and Deep Ganguli},
  title = {Introducing Anthropic Interviewer: What 1,250 professionals told us about working with AI},
  year = {2025},
  url = {https://www.anthropic.com/research/anthropic-interviewer},
}

@misc{aei-release-2026-10-v1.0,
  author = {Anthropic},
  title = {Anthropic Economic Index data (release-2026-10, v1.0)},
  year = {2026},
  url = {https://www.anthropic.com/economic-index},
}
```

## License

Code, scripts, and notebooks are released under the [MIT License](LICENSE). Underlying datasets retain Anthropic's CC BY 4.0 / CC-BY licenses.
