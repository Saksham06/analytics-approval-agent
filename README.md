# Campaign analytics · who authorized this query?

An analyst wants an answer in plain English. The data owner wants to see the query before it touches PostgreSQL. The workflow saves a constrained SQL plan to SQLite, pauses for review and resumes from a fresh graph instance.

[Public advertising export](https://github.com/SusanCloy/KAG_ConversionAnalysis/blob/main/KAG_conversion_data.csv) supplies campaign totals. Try “CTR by campaign for 936” or “cost per approval by campaign”. The grammar deliberately rejects free-form SQL. Only a boolean approval runs the query, which is recompiled, compared to the reviewed plan and executed in a read-only transaction with a timeout.

The automated example simulates denial and approval on different threads. For interactive review use the [review CLI](review.py) in the same running container. A checkpoint persists across Python process restarts in that container. This is a local demonstration with disposable credentials. Production review would require authenticated reviewers, separate database roles and durable shared storage.

## Reproduce

From this repository, run the same container check as [GitHub Actions](https://github.com/Saksham06/analytics-approval-agent/actions). Docker Compose downloads dependencies on first use.

~~~sh
docker compose up --build --abort-on-container-exit --exit-code-from lab
docker compose down -v
~~~

The lab runs [tests](test_lab.py) before the [experiment](run.py). The final JSON in the log records the result. Removing volumes clears only the disposable Compose project state.
