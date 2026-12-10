# MovieLens Explorer

**Mrudhun Arivalagan | DSCI 551: Foundations of Data Management | Fall 2026 | Individual project**

Which Comedy films have the highest average ratings after requiring at least 100 ratings? What has a particular viewer rated most recently? Answering these questions from separate movie, user and rating files requires joins, consistent filtering, aggregation and ordering. MovieLens Explorer provides a local MySQL application for answering them and measures how index choices change query execution.

The project includes five relational tables, a reproducible acquisition/load pipeline, six parameterized queries, a browser interface, a command-line interface, independent result verification, and saved physical-design experiments. It studies historical ratings; it does not predict personal preferences or exclude movies a viewer has already rated.

## Quick start in VS Code (Windows)

Extract the package, then use **File > Open Folder** to open the **movielens_explorer** folder containing `app.py`, `run.py` and `requirements.txt`. Open a new PowerShell terminal there. Run commands individually and stop if one fails.

Requirements: Python 3.10 or newer; a running MySQL Community Server **8.0.18+ in the 8.0 series, or 8.4**. The included experiment records use **MySQL 8.0.46, Python 3.13.15 and Windows 11**. MySQL Workbench is an optional client, not the database server. The Python dependency is pinned in [requirements.txt](requirements.txt).

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.local.json
```

If `py` is unavailable but `python` works, use `python -m venv .venv`. Edit `config.local.json` to match your MySQL host, port, user and database. The default database name is `movielens_explorer`. Keep an existing working configuration instead of overwriting it. Passwords are entered at the terminal prompt and are not stored in the configuration file.

**If this project database is already loaded on your computer**, confirm the counts and launch the interface:

```powershell
.\.venv\Scripts\python.exe run.py status
.\.venv\Scripts\python.exe app.py
```

**On a new database**, acquire the source, load it, verify it and launch:

```powershell
.\.venv\Scripts\python.exe run.py fetch
.\.venv\Scripts\python.exe run.py load
.\.venv\Scripts\python.exe run.py verify
.\.venv\Scripts\python.exe app.py
```

Open **http://127.0.0.1:8501**. Keep the terminal running; Ctrl+C stops the web application. Workbench can be closed, but MySQL Server must remain running. Future launches require only the `app.py` command. Use `app.py --port 8502` if port 8501 is occupied.

The database lives in MySQL Server, not inside the repository. Downloading or cloning the code does not copy the database. Loading requires permission to create the dedicated database and tables; benchmarking also requires index DDL permissions. The loader refuses to overwrite existing project tables. `run.py load --rebuild` explicitly replaces the five recognized project tables; it is not needed to launch an existing database.

For macOS/Linux, create the environment with `python3 -m venv .venv`, install using `.venv/bin/python -m pip install -r requirements.txt`, copy the configuration with `cp config.example.json config.local.json`, and use `.venv/bin/python` for the commands above.

### Download troubleshooting

`fetch` downloads the official [MovieLens 1M archive](https://files.grouplens.org/datasets/movielens/ml-1m.zip), verifies its SHA-256 fingerprint, and validates all records. If Python reports a certificate-verification error, download that official archive through a browser with a valid HTTPS connection, create a `data` folder beside `run.py`, and save it as `data/ml-1m.zip`. Do not extract the dataset ZIP. Rerun `fetch` to validate it. Certificate verification remains enabled.

If `requirements.txt` is not found, run `Get-Location` and `Get-ChildItem`: the terminal must be in the folder containing that file. If MySQL reports access denied or connection refused, check the account/password, service and port in the local configuration.

## Interface and commands

The browser's **Query explorer** and **Schema & data** pages retrieve live MySQL results. **Index experiments** and **Pipeline & validation** read saved evidence from `results/`; refreshing those pages does not rerun benchmarks or verification. The browser displays SQL, bound parameters, paginated results and CSV export. It binds only to the local computer and is intended for local use.

From the project root, use your environment's Python:

```powershell
.\.venv\Scripts\python.exe run.py menu
.\.venv\Scripts\python.exe run.py query q2 --genre Comedy --min-ratings 100 --top-n 20 --show-sql
.\.venv\Scripts\python.exe run.py query q4 --start 2001-01-01 --end 2001-01-08
.\.venv\Scripts\python.exe run.py benchmark --query q4
.\.venv\Scripts\python.exe run.py benchmark
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The menu uses genre names, such as `Comedy`, rather than numeric genre IDs. Use `run.py --help` for command details. A custom CLI configuration goes before the command: `run.py --config path/to/config.json status`. SQL files use Connector/Python placeholders such as `%(genre)s`; execute them through the application rather than pasting those placeholders unchanged into Workbench.

## Data and schema

Source: [GroupLens MovieLens 1M](https://grouplens.org/datasets/movielens/1m/). The acquisition uses a fixed downloadable archive, not a rate-limited API.

| Table | Rows | Purpose |
|---|---:|---|
| users | 6,040 | User identifiers and age-group codes |
| movies | 3,883 | Original movie identifiers, titles and release years |
| genres | 18 | Unique genre names |
| movie_genres | 6,408 | Movie-to-genre memberships |
| ratings | 1,000,209 | One rating per user/movie pair with its UTC timestamp |

The saved baseline allocation estimate is **115,294,208 bytes (109.953 MiB)**, including data and indexes. This is InnoDB metadata, not an exact disk-file measurement. Ratings cover **April 25, 2000 through February 28, 2003 UTC**. The [design document](docs/DESIGN.md) explains the ER model, keys, transformations and complete SQL workload.

## Query workload

| Query | Application question | Main operations |
|---|---|---|
| Q1 | Which films in a genre were released within a chosen year range? | Three-table join, selection, ordering |
| Q2 | Which films rank highest in a genre after requiring a minimum rating count? | Four-table join, AVG/COUNT, GROUP BY, HAVING, top-N sort |
| Q3 | What has one viewer rated, newest first? | User selection, join, ordering |
| Q4 | What are the latest 50 five-star ratings in a UTC interval? | Rating/date filters, ordered LIMIT |
| Q5 | How did rating activity change by calendar year-month? | Date filtering, grouped counts |
| Q6 | How do average ratings and participation differ by age group within a genre? | Four-table join, grouped means/counts, distinct users |

Date ranges are half-open: `start <= rated_at < end`. Q1 includes both release-year endpoints. All top-N queries have explicit tie-breaking. Q6 averages individual ratings, not user averages. A film in several genres contributes once when exactly one genre is selected.

## Recorded experiments

Median normal-query execution plus result retrieval, five measured repetitions after warm-up:

| Query / condition | Baseline (ms) | Date index (ms) | Composite candidate (ms) |
|---|---:|---:|---:|
| Q4 / one week | 507.258 | 2.854 | 0.636: `(rating, rated_at)` |
| Q4 / full date span | 610.951 | 71.851 | 2.233: `(rating, rated_at)` |
| Q3 / user 1 | 0.772 | — | 0.819: `(user_id, rated_at)` |
| Q2 / Comedy, minimum 100 | 6,546.214 | — | 4,831.242: `(movie_id, rating)` |

The Q4 composite design supported filtering, ordering and early stopping. Q3 removed a small sort without a demonstrated latency improvement. Q2 benefited from a covering lookup but still aggregated and sorted. See [experiment methods, plans and interpretation](docs/EXPERIMENTS.md).

These are saved measurements from one Windows environment, not guarantees for another machine. Result hashes match across designs within each condition, and every saved run confirms restoration of baseline indexes. Candidate indexes are created and removed by the benchmark; they are not left installed for ordinary GUI queries.

## Repository contents

| Path | Responsibility |
|---|---|
| `app.py` | Browser application entry point |
| `run.py` | Command-line entry point |
| `config.example.json` | Portable connection-settings template |
| `movielens/dataset.py` | Acquisition, parsing, transformations, source validation |
| `movielens/db.py` | Connections, schema creation, transactional data loading |
| `movielens/queries.py` | Query catalog, defaults and input validation |
| `movielens/cli.py` | Menu, individual commands and CSV output |
| `movielens/web.py` | Local HTTP server and database-backed API |
| `movielens/experiments.py` | Controlled index experiments, plans, timings and cleanup |
| `movielens/verify.py` | Independent source-versus-MySQL query checks |
| `sql/` | Executable schema and six query definitions |
| `web/` | Browser HTML, CSS and JavaScript |
| `tests/` | Input-validation unit tests |
| `docs/DESIGN.md` | Data model, schema decisions and workload explanations |
| `docs/EXPERIMENTS.md` | Recorded methods, results, plans and limitations |
| `results/` | Source validation, database status, query verification and canonical benchmark records |

Each retained benchmark folder contains `environment.json`, `results.json` and `cleanup.json`. Together they preserve all raw timings, plans, SQL, parameters, index metadata and answer hashes. Duplicate per-design exports are unnecessary for the saved evidence; the benchmark can regenerate them locally. `.gitignore` keeps canonical evidence eligible for version control while excluding source data, local settings and environments.

## Reproducibility and validation

[Source validation](results/data_validation.json) records the archive fingerprint, counts, rating distribution, references and pair uniqueness. [Database status](results/database_status.json) records MySQL 8.0.46 counts and allocation estimates. [Query verification](results/query_verification.json) records independent checks of all six answers, ordering, UTC boundaries and constraint rejection. Default result counts are Q1=743, Q2=20, Q3=53, Q4=50, Q5=12 and Q6=7. The GUI's initial Q4 interval is one week; the CLI verification uses the default full year 2001.

To reproduce full correctness verification, run `fetch`, load a new database if necessary, and run `verify`. The unit tests exercise input validation without requiring MySQL; they do not replace database verification. The included reports document the recorded runs. A fresh MySQL run is needed to validate a different computer's setup and measure its performance.

## Data attribution

Raw MovieLens files and database dumps are excluded. Download the archive directly from GroupLens. The dataset's supplied README specifies attribution and requires separate permission for redistribution; see the [source README and usage terms](https://files.grouplens.org/datasets/movielens/ml-1m-README.txt). No endorsement is claimed.

F. Maxwell Harper and Joseph A. Konstan. 2015. **The MovieLens Datasets: History and Context.** ACM Transactions on Interactive Intelligent Systems 5(4), Article 19. https://doi.org/10.1145/2827872

## Final submission

This repository contains code and reproducibility materials. It does not replace the separate final report. The course guidelines, section 12(J), require uploading relevant code and reproducibility materials to a Google Drive folder and including a shareable Google Drive link in the report. A GitHub repository may accompany that submission. The final report should present the motivation, data, ER model, workload SQL, physical-design choices, measured plans/results, findings and limitations.
