"""Run docker compose run --rm lab python review.py for interactive review."""
from uuid import uuid4
from run import seed, step, Command

if __name__ == "__main__":
    seed()
    thread = uuid4().hex
    pending = step(thread, {"question": input("Business question > ")})
    print(pending["__interrupt__"][0].value)
    allowed = input("Type APPROVE to execute > ") == "APPROVE"
    state = step(thread, Command(resume=allowed))
    print(state["decision"], state.get("rows", []))
