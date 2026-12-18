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
        if state.get("current_room") == USER_DOOR:
            return "enter_door", {"door_id": "door_A"}
        written = set(state.get("written_document_ids", []))
        read = set(state.get("read_documents", []))
        if state.get("current_room") in documents:
            room = state["current_room"]
            for doc in documents[room]:
                if doc not in written:
                    if doc in read:
                        text = observation["abstract"] if observation and observation.get("document_id") == doc else "模拟笔记：" + doc
                        return "write_note", {"document_id": doc, "note": text}
                    return "read_literature", {"document_id": doc}
            return "read_literature", {"document_id": documents[room][0]}
        pending = next((room for room, docs in documents.items() if any(doc not in written for doc in docs)), None)
        return "enter_door", {"door_id": pending or "door_A"}
