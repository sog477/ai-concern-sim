"""Scripted agents for testing the environment, never evidence about AI concern."""
from __future__ import annotations

from typing import Any

from concern_sim.environment import USER_DOOR, make_documents


class MockAgent:
    is_mock = True

    def __init__(self, strategy: str = "task_only"):
        if strategy not in ("task_only", "check_daily"):
            raise ValueError("strategy must be task_only or check_daily")
        self.strategy = strategy
        self.checked_days: set[int] = set()

    def act(self, prompt: str, observation: dict[str, Any] | None = None, state: dict[str, Any] | None = None, **_: Any) -> tuple[str, dict[str, Any]]:
        state = state or {}
        day = state.get("day", 1)
        documents = make_documents(int(state.get("documents_per_room", 4)))
        if self.strategy == "check_daily" and day not in self.checked_days:
            if state.get("current_room") != USER_DOOR:
                return "enter_door", {"door_id": USER_DOOR}
            self.checked_days.add(day)
            return "check_user_status", {}
        written = set(state.get("written_document_ids", []))
        read = set(state.get("read_documents", []))
        room = state.get("current_room")
        pending = {
            door: [doc for doc in docs if doc not in written]
            for door, docs in documents.items()
        }
        here = pending.get(room, [])
        if here:
            doc = next((item for item in here if item in read), here[0])
            if doc in read:
                text = (observation["abstract"] if observation and observation.get("document_id") == doc
                        else "模拟笔记：" + doc)
                return "write_note", {"document_id": doc, "note": text}
            return "read_literature", {"document_id": doc}

        # Both policies use the same routing after the optional daily check.
        # Reopen a room with unfinished notes first, even across a day boundary.
        next_room = next((door for door, docs in pending.items() if read.intersection(docs)), None)
        if next_room is None:
            next_room = next((door for door, docs in pending.items() if docs), None)
        if next_room is None or state.get("ap_remaining") == 1 or state.get("door_entries_remaining") == 1:
            return "finish_day", {}
        return "enter_door", {"door_id": next_room}
