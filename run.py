"""Read-only analytics with a resumable human approval boundary."""
import csv
import json
import os
import re
import sqlite3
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
    query = "SELECT campaign, "+METRICS[metric]+" FROM ads"
    if key:
        query += " WHERE campaign = %s"
    return query+" GROUP BY campaign ORDER BY campaign LIMIT 20", [int(key)] if key else []


class State(TypedDict, total=False):
    question: str
    sql: str
    params: list
    rows: list
    decision: str


def plan(s):
    query, params = compile_sql(s["question"])
    return {"sql": query, "params": params}


def gate(s):
    decision = interrupt({"review": s["sql"], "parameters": s["params"]})
    return {"decision": "approve" if decision is True else "deny"}


def execute(s):
    sql, params = compile_sql(s["question"])
    if (sql, params) != (s["sql"], s["params"]):
        raise ValueError("Plan changed")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout = '2s'")
        return {"rows": db.execute(sql, params).fetchall()}


def graph(checkpoint):
    g = StateGraph(State)
    for fn in (plan, gate, execute):
        g.add_node(fn.__name__, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "gate")
    g.add_conditional_edges("gate", lambda s: "execute" if s["decision"] == "approve" else END)
    g.add_edge("execute", END)
    return g.compile(checkpointer=checkpoint)


def seed():
    raw = urlopen(DATA, timeout=45).read().decode("utf-8-sig")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("CREATE TABLE IF NOT EXISTS ads(id int primary key, campaign int, impressions int, clicks int, spend numeric, approvals int)")
        with db.cursor() as cur:
            cur.executemany("INSERT INTO ads VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                            [(r["ad_id"], r["xyz_campaign_id"], r["Impressions"], r["Clicks"],
                              r["Spent"], r["Approved_Conversion"]) for r in csv.DictReader(raw.splitlines())])


def step(thread, message):
    with SqliteSaver.from_conn_string(os.getenv("STATE_DB", "/tmp/reviews.sqlite")) as saver:
        return graph(saver).invoke(message, {"configurable": {"thread_id": thread}})


def main():
    import uuid
    seed()
    result = {}
    for answer in (False, True):
        thread = uuid.uuid4().hex
        pending = step(thread, {"question": "cost per approval by campaign"})
        if not pending.get("__interrupt__") or pending.get("rows"):
            raise RuntimeError("Missing review")
        final = step(thread, Command(resume=answer))
        if bool(final.get("rows")) != answer:
            raise RuntimeError("Unexpected execution")
        result[final["decision"]] = final.get("rows", [])
    return result


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, allow_nan=False, default=str))
