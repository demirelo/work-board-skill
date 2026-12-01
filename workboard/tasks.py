"""Local task work. Comments and checklists never approve an agent decision."""

import re
import uuid
from datetime import date, timedelta

from . import store

STAGES = {"todo": "To do", "doing": "In progress", "done": "Done"}
PRIORITIES = {"now": "High", "today": "Normal", "later": "Low"}
FIELDS = {
    "title": "Title",
    "description": "Description",
    "project": "Project",
    "stage": "Status",
    "priority": "Priority",
    "due": "Due date",
    "assignee": "Assignee",
    "effort": "Estimate",
}


def field_values(values):
    if not isinstance(values, dict) or values.keys() - FIELDS.keys():
        raise ValueError("Unknown task field.")
    fields = dict(values)
    for key, value in fields.items():
        if key in ("stage", "priority"):
            if value not in (STAGES if key == "stage" else PRIORITIES):
                raise ValueError(f"Invalid {FIELDS[key].lower()}.")
        elif key == "effort":
            if value is not None and (type(value) is not int or not 1 <= value <= 100000):
                raise ValueError("Use a positive estimate in minutes.")
        elif key == "due":
            if value and (
                not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value)
            ):
                raise ValueError("Use a date in YYYY-MM-DD format.")
            if value:
                date.fromisoformat(value)
            elif value != "":
                raise ValueError("Invalid due date.")
        else:
            limit = {"title": 500, "description": 8000, "project": 160, "assignee": 160}[key]
            fields[key] = store.text_value(value, key, limit, required=key in ("title", "project"))
    return fields


def update(db, request):
    token = uuid.UUID(str(request["requestId"])).hex
    action = request["action"]
    key = (
        "task-" + token
        if action == "create"
        else store.text_value(request["id"], "item ID", 180, True)
    )
    digest = store.digest(request)
    with store.transaction(db):
        previous = db.execute("SELECT digest,result FROM task_ops WHERE id=?", (token,)).fetchone()
        if previous:
            if previous["digest"] != digest:
                raise store.Conflict("This request ID already belongs to another change.")
            return {"id": key, "version": previous["result"]}
        version = request.get("version", 0)
        if type(version) is not int or version < 0:
            raise ValueError("Invalid task version.")
        found = db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()
        item = (
            store.unpack(found)
            if found
            else {"comments": [], "subtasks": [], "activity": [], "saved": False}
        )
        if version != (found["version"] if found else 0) or (action == "create" and found):
            raise store.Conflict("This item changed. Reopen its details to use the latest version.")
        native = action == "create" or item.get("kind") == "task"
        if not native:
            card = store.read(db, "cards", key)
            item["kind"] = "decision"
        stamp = store.timestamp()
        if action == "create":
            fields = field_values(request["fields"])
            if not fields.get("title"):
                raise ValueError("Enter a task title.")
            item.update(
                kind="task", project="Personal", priority="today", stage="todo", createdAt=stamp
            )
            item.update(fields)
            entries = ["Created task"]
        elif action == "fields":
            fields = field_values(request["fields"])
            if not native:
                if fields.keys() - {"stage", "assignee", "due", "effort"}:
                    raise ValueError("Edit decision text and choices through the decision owner.")
                if "stage" in fields and (
                    fields["stage"] == "done" or card.get("status") == "answered"
                ):
                    raise ValueError("Use the decision card to record an answer.")
            entries = []
            for name, value in fields.items():
                if item.get(name, "" if name != "effort" else None) != value:
                    entries.append(
                        "Moved to " + STAGES[value]
                        if name == "stage"
                        else "Updated " + FIELDS[name].lower()
                    )
                    item[name] = value
        elif action == "save":
            if type(request.get("saved")) is not bool:
                raise ValueError("Choose a saved state.")
            item["saved"] = request["saved"]
            entries = []
        elif action in ("comment", "subtask"):
            text = store.text_value(
                request["text"], action, 4000 if action == "comment" else 500, True
            )
            if action == "comment":
                item["comments"].append({"id": token, "text": text, "at": stamp, "author": "You"})
                entries = ["Added a comment"]
            else:
                item["subtasks"].append({"id": token, "text": text, "done": False})
                entries = ["Added subtask · " + text]
        elif action == "toggle":
            part = next((s for s in item["subtasks"] if s["id"] == request["subtask"]), None)
            if part is None or type(request.get("done")) is not bool:
                raise ValueError("Choose a subtask and a completion state.")
            part["done"] = request["done"]
            entries = [("Completed" if part["done"] else "Reopened") + " subtask · " + part["text"]]
        else:
            raise ValueError("Unknown task action.")
        item["updatedAt"] = stamp
        item["activity"].extend({"text": entry, "at": stamp} for entry in entries)
        result = store.write(db, "tasks", key, item, version)
        db.execute("INSERT INTO task_ops VALUES(?,?,?)", (token, digest, result["version"]))
        return {"id": key, "version": result["version"]}


def seed_demo(db):
    today = date.today()
    samples = [
        ("Map the checkout retry path", "Atlas", "doing", "now", "Rin Park", 1, 45),
        ("Verify the mobile checkout build", "Atlas", "done", "today", "Alex Kim", -1, 30),
        ("Prepare the partner walkthrough", "Studio", "doing", "today", "Sam Rivera", 2, 60),
        ("Share the research call notes", "Studio", "done", "later", "Sam Rivera", -1, 20),
        ("Edit the release announcement", "Northstar", "doing", "today", "Maya Chen", 2, 30),
        ("Check the setup guide links", "Northstar", "done", "later", "Leo Park", -2, 15),
    ]
    for title, project, stage, priority, person, days, effort in samples:
        token = uuid.uuid5(uuid.NAMESPACE_URL, "workboard/demo/" + title).hex
        if db.execute("SELECT 1 FROM tasks WHERE id=?", ("task-" + token,)).fetchone():
            continue
        result = update(
            db,
            {
                "requestId": token,
                "action": "create",
                "fields": {
                    "title": title,
                    "project": project,
                    "stage": stage,
                    "priority": priority,
                    "assignee": person,
                    "due": (today + timedelta(days=days)).isoformat(),
                    "effort": effort,
                },
            },
        )
        if title == "Prepare the partner walkthrough":
            for action, text in [
                ("subtask", "Review the revised timeline"),
                ("comment", "@me Please check the updated dates before the call."),
            ]:
                result = update(
                    db,
                    {
                        **result,
                        "requestId": uuid.uuid5(uuid.NAMESPACE_URL, token + action).hex,
                        "action": action,
                        "text": text,
                    },
                )
