"""Startup for the academic system: give modules the model, and import the modules that register follow-ups
and background job types (syllabus facts run before grades, so new grading categories are used right away)."""


def start(app_state) -> None:
    from app.academic import llm
    llm.configure(app_state)
    from app.academic import jobs, syllabus_facts, grades, study, lectures  # noqa: F401
    jobs.resume_interrupted()
