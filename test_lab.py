import os
import unittest
import run


class Checks(unittest.TestCase):
    def test_parameter(self):
        sql, values = run.compile_sql("CTR by campaign for 936")
        self.assertNotIn("936", sql)
        self.assertEqual(values, [936])

    def test_out_of_scope(self):
        with self.assertRaises(ValueError):
            run.compile_sql("show individual customer records")

    def test_denial(self):
        from langgraph.checkpoint.memory import InMemorySaver
        from unittest.mock import patch
        with patch.object(run.psycopg, "connect") as action:
            app = run.graph(InMemorySaver())
            c = {"configurable": {"thread_id": "review"}}
            app.invoke({"question": "ctr by campaign", "snapshot": "fixture"}, c)
            app.invoke(run.Command(resume="yes"), c)
            action.assert_not_called()

    def test_expiry_and_identity(self):
        for approved, reviewer, now, decision in [
                (True, "sam", 9, "approve"), (True, "sam", 10, "expired"),
                ("true", "sam", 1, "deny"), (True, " ", 1, "deny")]:
            verdict = run.assess(dict(approved=approved, reviewer=reviewer), 10, now)
            self.assertEqual(verdict["decision"], decision)

    def test_changed_parameters(self):
        sql, _ = run.compile_sql("ctr by campaign for 936")
        with self.assertRaisesRegex(ValueError, "Plan changed"):
            run.execute(dict(decision="approve", reviewer="operator", sql=sql,
                             question="ctr by campaign for 936", params=[916]))

    def test_invalid_export(self):
        header = b"ad_id,xyz_campaign_id,Impressions,Clicks,Spent,Approved_Conversion\n"
        row = b"1,936,100,0,0,1\n"
        self.assertEqual(len(run.parse_export(header+row)), 1)
        for invalid in (header, header+row+row, header+b"1,936,1,2,0,0",
                        header+b"1,936,1,1,NaN,0"):
            with self.assertRaises(ValueError):
                run.parse_export(invalid)

    @unittest.skipUnless(os.getenv("STATE_DB") and os.getenv("DATABASE_URL"), "requires Compose")
    def test_review_survives_process_exit(self):
        import json
        import subprocess
        import sys

        def cli(*args, reject=False):
            proc = subprocess.run([sys.executable, "review.py", *args],
                                  capture_output=True, text=True, timeout=30)
            if reject:
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("no longer awaiting review", proc.stderr)
                return
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

        for action in ("approve", "deny"):
            ticket = cli("submit", "ctr by campaign for 936")["ticket"]
            self.assertFalse(cli("show", ticket).get("rows"))
            decision = cli(action, ticket, "--reviewer", "ci")
            self.assertEqual(decision["decision"], action)
            self.assertEqual(bool(decision.get("rows")), action == "approve")
            self.assertEqual(cli("show", ticket)["decision"], action)
            cli("approve", ticket, "--reviewer", "second", reject=True)
