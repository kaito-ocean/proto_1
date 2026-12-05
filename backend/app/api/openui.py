"""OpenUI (interactive replies): check-and-fill a block for the Mac app, and run the actions its buttons ask for.

Actions that change data are only sent after the user confirmed them in the app; they run here through the same
task services the rest of the app uses, and are written into the conversation so the AI knows what happened."""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import Conversation, Message, utcnow
from app.db.session import get_db
from app.schemas.tasks import TaskCreate, TaskOut
from app.services import tasks as tasks_svc
from app.services.common import NotFound, user_tz
from app.services.openui import library

router = APIRouter(prefix="/openui", tags=["openui"])


class RenderIn(BaseModel):
    source: str = Field(max_length=20000)


@router.post("/render")
def render(data: RenderIn, db: Session = Depends(get_db)):
    """One ```openui-lang block → a checked tree with real task/event data (or ok=false with the reasons)."""
    return library.render(db, data.source)


class ActionIn(BaseModel):
    name: str
    args: dict = Field(default_factory=dict)
    conversation_id: int | None = None


DATA_ACTIONS = {"CompleteTask", "StartTimer", "AddTask", "AddTasks"}


@router.post("/action")
def run_action(data: ActionIn, db: Session = Depends(get_db)):
    """Run a data-changing action from an interactive reply (after the user confirmed it in the app)."""
    if data.name not in DATA_ACTIONS:
        raise HTTPException(422, f"'{data.name}' isn't an action that runs here")
    try:
        if data.name == "CompleteTask":
            t = tasks_svc.complete_task(db, int(data.args["taskId"]))
            summary, out = f"Marked “{t.title}” as done", {"task": TaskOut.model_validate(t).model_dump(mode="json")}
        elif data.name == "StartTimer":
            t = tasks_svc.start_task(db, int(data.args["taskId"]))
            summary, out = f"Started the timer for “{t.title}”", {"task": TaskOut.model_validate(t).model_dump(mode="json")}
        elif data.name == "AddTask":
            title = str(data.args.get("title") or "").strip()[:200]
            if not title:
                raise ValueError("a title is needed")
            due = datetime.fromisoformat(data.args["due"]) if data.args.get("due") else None
            if due is not None and due.tzinfo is None:
                due = due.replace(tzinfo=user_tz(db))  # the model writes local times
            t = tasks_svc.create_task(db, TaskCreate(title=title, due_at=due, due_has_time=due is not None or None))
            summary, out = f"Added the task “{t.title}”", {"task": TaskOut.model_validate(t).model_dump(mode="json")}
        else:  # AddTasks: a checklist's items, all at once
            titles = [str(x).strip()[:200] for x in (data.args.get("titles") or []) if str(x).strip()][:30]
            if not titles:
                raise ValueError("no items to add")
            made = [tasks_svc.create_task(db, TaskCreate(title=x)) for x in titles]
            summary = f"Added {len(made)} task{'s' if len(made) != 1 else ''} to the To-Do List"
            out = {"tasks": [TaskOut.model_validate(t).model_dump(mode="json") for t in made]}
    except NotFound:
        raise HTTPException(404, "That task doesn't exist anymore.")
    except (KeyError, ValueError, TypeError) as e:  # includes pydantic's ValidationError
        raise HTTPException(422, f"Invalid action: {e}")
    if data.conversation_id is not None and db.get(Conversation, data.conversation_id) is not None:
        db.add(Message(conversation_id=data.conversation_id, role="tool", tool_name="ui_action",
                       content=json.dumps({"status": "confirmed_and_executed", "summary": summary})))
        conv = db.get(Conversation, data.conversation_id)
        conv.updated_at = utcnow()
        db.commit()
    return {"ok": True, "summary": summary, **out}
