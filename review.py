"""Submit and review from separate containers sharing a checkpoint volume."""
import argparse
import json
import os
import uuid
from run import step, graph, revision, Command, SqliteSaver


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("submit").add_argument("question")
    for action in ["show", "approve", "deny"]:
        cmd = commands.add_parser(action)
        cmd.add_argument("ticket", type=lambda x: uuid.UUID(x).hex)
        if action != "show":
            cmd.add_argument("--reviewer", required=True)
    args = parser.parse_args()
    if args.action == "submit":
        ticket = uuid.uuid4().hex
        state = step(ticket, {"question": args.question, "snapshot": revision()})
        return {"ticket": ticket, **state["__interrupt__"][0].value}
    with SqliteSaver.from_conn_string(os.environ["STATE_DB"]) as saver:
        app = graph(saver)
        config = {"configurable": {"thread_id": args.ticket}}
        state = app.get_state(config)
        if not state.values:
            parser.error("Unknown ticket")
        if args.action == "show":
            return state.values
        if state.next != ("gate",):
            parser.error("Ticket no longer awaiting review")
        return app.invoke(Command(resume={"approved": args.action == "approve",
                                          "reviewer": args.reviewer}), config)


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, default=str))
