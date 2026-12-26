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
            app.invoke({"question": "ctr by campaign"}, c)
            app.invoke(run.Command(resume="yes"), c)
            action.assert_not_called()
