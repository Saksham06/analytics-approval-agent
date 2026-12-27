"""Read-only analytics with a resumable human approval boundary."""
import csv
import json
import os
import re
import time
from decimal import Decimal
from hashlib import sha256
from urllib.request import urlopen
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.sqlite import SqliteSaver
import psycopg

DATA = "https://raw.githubusercontent.com/SusanCloy/KAG_ConversionAnalysis/main/KAG_conversion_data.csv"
METRICS = {"ctr": "SUM(clicks)::float/NULLIF(SUM(impressions),0)",
           "cost per approval": "SUM(spend)::float/NULLIF(SUM(approvals),0)"}


def compile_sql(question):
    m = re.fullmatch(r"(?:show )?(ctr|cost per approval) by campaign(?: for (\d{1,8}))?\??",
                     question.lower().strip())
    if not m:
        raise ValueError("Unsupported question")
    metric, key = m.groups()
    query = "SELECT campaign, "+METRICS[metric]+" FROM reporting.ads"
    if key:
        query += " WHERE campaign = %s"
    return query+" GROUP BY campaign ORDER BY campaign LIMIT 20", [int(key)] if key else []


class State(TypedDict, total=False):
    question: str
    sql: str
    params: list
    rows: list
    decision: str
    snapshot: str
    expires: int
    reviewer: str


def plan(s):
    query, params = compile_sql(s["question"])
    return {"sql": query, "params": params, "snapshot": s["snapshot"],
            "expires": int(time.time()) + 900, "rows": []}


def gate(s):
    response = interrupt({"review": s["sql"], "parameters": s["params"],
                          "revision": s["snapshot"], "expires_unix": s["expires"]})
    return assess(response, s["expires"], time.time())


def assess(response, expires, now):
    if now >= expires:
        return {"decision": "expired", "reviewer": ""}
    if not isinstance(response, dict):
        return {"decision": "deny", "reviewer": ""}
    reviewer = response.get("reviewer")
    if not isinstance(reviewer, str) or not reviewer.strip():
        return {"decision": "deny", "reviewer": ""}
    return {"decision": "approve" if response.get("approved") is True else "deny",
            "reviewer": reviewer.strip()}


def execute(s):
    if s.get("decision") != "approve" or not s.get("reviewer"):
        raise PermissionError("Review required")
    sql, params = compile_sql(s["question"])
    if (sql, params) != (s["sql"], s["params"]):
        raise ValueError("Plan changed")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.execute("SET LOCAL statement_timeout = '2s'")
        revision = db.execute("SELECT revision FROM reporting.export").fetchone()[0]
        if revision != s["snapshot"]:
            return {"decision": "stale", "rows": []}
        if time.time() >= s["expires"]:
            return {"decision": "expired", "rows": []}
        rows = db.execute(sql, params).fetchall()
        if time.time() >= s["expires"]:
            return {"decision": "expired", "rows": []}
        return {"rows": rows}


def graph(checkpoint):
    g = StateGraph(State)
    for fn in (plan, gate, execute):
        g.add_node(fn.__name__, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "gate")
    g.add_conditional_edges("gate", lambda s: "execute" if s["decision"] == "approve" else END)
    g.add_edge("execute", END)
    return g.compile(checkpointer=checkpoint)


def parse_export(raw):
    rows = []
    ids = set()
    for r in csv.DictReader(raw.decode("utf-8-sig").splitlines()):
        ad, campaign, views, clicks, approvals = [int(r[k]) for k in
            ("ad_id", "xyz_campaign_id", "Impressions", "Clicks", "Approved_Conversion")]
        spend = Decimal(r["Spent"])
        if (ad in ids or min(ad, campaign, views, clicks, approvals) < 0
                or clicks > views or not spend.is_finite() or spend < 0):
            raise ValueError("Reject conflicting or invalid export")
        ids.add(ad)
        rows.append((ad, campaign, views, clicks, spend, approvals))
    if not rows:
        raise ValueError("Empty export")
    return rows


def seed():
    raw = urlopen(DATA, timeout=45).read()
    rows = parse_export(raw)
    if len(rows) < 1000:
        raise ValueError("Incomplete input")
    revision = sha256(raw).hexdigest()
    with psycopg.connect(os.environ["LOADER_URL"]) as db:
        db.execute("SELECT pg_advisory_xact_lock(936)")
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='report_reader'").fetchone():
            db.execute("CREATE ROLE report_reader LOGIN PASSWORD 'reader-local'")
        db.execute("CREATE SCHEMA IF NOT EXISTS reporting")
        db.execute("""CREATE TABLE IF NOT EXISTS reporting.ads(
                   id int primary key, campaign int, impressions int, clicks int,
                   spend numeric, approvals int)""")
        db.execute("CREATE TABLE IF NOT EXISTS reporting.export(revision text primary key)")
        db.execute("DELETE FROM reporting.ads")
        db.execute("DELETE FROM reporting.export")
        with db.cursor() as cur:
            cur.executemany("INSERT INTO reporting.ads VALUES (%s,%s,%s,%s,%s,%s)", rows)
        db.execute("INSERT INTO reporting.export VALUES (%s)", (revision,))
        db.execute("GRANT USAGE ON SCHEMA reporting TO report_reader")
        db.execute("GRANT SELECT ON reporting.ads, reporting.export TO report_reader")
    print(json.dumps({"loaded": len(rows), "revision": revision}))


def revision():
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        return db.execute("SELECT revision FROM reporting.export").fetchone()[0]


def step(thread, message):
    with SqliteSaver.from_conn_string(os.getenv("STATE_DB", "/tmp/reviews.sqlite")) as saver:
        return graph(saver).invoke(message, {"configurable": {"thread_id": thread}})


def main():
    import uuid
    if "LOADER_URL" in os.environ:
        raise RuntimeError("Reader must not have loader credentials")
    current = revision()
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        try:
            db.execute("UPDATE reporting.ads SET clicks=clicks WHERE FALSE")
        except psycopg.errors.InsufficientPrivilege:
            db.rollback()
        else:
            raise RuntimeError("Reader can modify reports")
    result = {"reader_write_rejected": True, "revision": current}
    for answer in (False, True):
        thread = uuid.uuid4().hex
        pending = step(thread, {"question": "cost per approval by campaign", "snapshot": current})
        if not pending.get("__interrupt__") or pending.get("rows"):
            raise RuntimeError("Missing review")
        final = step(thread, Command(resume={"reviewer": "ci", "approved": answer}))
        if bool(final.get("rows")) != answer:
            raise RuntimeError("Unexpected execution")
        result[final["decision"]] = final.get("rows", [])
    thread = uuid.uuid4().hex
    step(thread, {"question": "ctr by campaign", "snapshot": "simulated-previous-export"})
    final = step(thread, Command(resume={"reviewer": "ci", "approved": True}))
    if final["decision"] != "stale" or final["rows"]:
        raise RuntimeError("Outdated approval accepted")
    result["changed_export"] = final["decision"]
    return result


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, allow_nan=False, default=str))
