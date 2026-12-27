# Campaign reporting with reviewable SQL

An analyst requests cost per approval. A reviewer checks the campaign filter and metric definition before execution. If the export changes overnight, the earlier approval should no longer authorize a report.

## Run a review across containers

~~~sh
docker compose build
docker compose run --rm lab
docker compose run --rm --no-deps lab python review.py submit "cost per approval by campaign for 936"
~~~

Copy the returned ticket ID into TICKET. The next commands each start a new Python process. The named volume preserves the LangGraph checkpoint and decision.

~~~sh
docker compose run --rm --no-deps lab python review.py show TICKET
docker compose run --rm --no-deps lab python review.py approve TICKET --reviewer analyst
docker compose run --rm --no-deps lab python review.py show TICKET
~~~

Use deny in place of approve to refuse a request. Try "CTR by campaign" for a second ticket. A completed ticket cannot be approved again through the CLI. Use docker compose down to stop the services. Adding -v discards the demo database and review records.

## What happens at each boundary

- **Ingestion.** A separate loader checks the [public advertising export](https://github.com/SusanCloy/KAG_ConversionAnalysis/blob/main/KAG_conversion_data.csv) for duplicate IDs, invalid counts and nonfinite spend. It replaces the report and its source digest in one PostgreSQL transaction. A rejected refresh preserves the previous snapshot.
- **Planning.** A constrained parser supports CTR and cost per approval, optionally filtered by campaign. CTR uses total clicks divided by total impressions. Cost per approval uses total spend divided by approved conversions. A zero denominator returns null. The source does not establish a currency or causal impact.
- **Approval.** Reviewers see the SQL, bound parameters, export revision and expiry. A ticket expires after 15 minutes. The reader recompiles the plan and checks the revision in the same repeatable-read transaction as the report. A stale ticket returns no rows.
- **Execution.** Only the loader receives administrator credentials. The report role can select from two reporting tables. A read-only transaction, two-second timeout and 20-row limit further bound execution.

[Automated checks](https://github.com/Saksham06/analytics-approval-agent/actions) attempt a zero-row write with the reader account, exercise approval and denial, and simulate a previous export digest. [Tests](test_lab.py) cover malformed inputs, expiry and changed parameters.

This is a single-reviewer local workflow. Reviewer names are self-reported. The checkpoint is editable by the local operator. Concurrent approvals, authenticated identities and independent audit retention require additional controls. The example credentials are disposable. Use an isolated Compose environment.

[Workflow](run.py) · [Review CLI](review.py)
