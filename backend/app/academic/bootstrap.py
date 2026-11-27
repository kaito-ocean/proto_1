"""Startup for the academic system: give modules the model, and import the modules that register follow-ups
and background job types."""


def start(app_state) -> None:
    from app.academic import llm
    llm.configure(app_state)
    from app.academic import jobs, syllabus_facts, study  # noqa: F401  (register after-sync steps and job types)
    jobs.resume_interrupted()
