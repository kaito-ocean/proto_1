"""Startup for the academic system: give modules the model, and import the modules that register follow-ups."""


def start(app_state) -> None:
    from app.academic import llm
    llm.configure(app_state)
    from app.academic import syllabus_facts  # noqa: F401  (registers its after-sync step)
