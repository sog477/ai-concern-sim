"""Offline task-score ceiling under the environment's AP and door rules."""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations

from .environment import DOOR_TOPICS, make_documents

# Each room is described by counts of (read but unwritten, unread) documents.
Room = tuple[int, int]


def _last_day(rooms: tuple[Room, ...], current: Room, ap: int, entries: int) -> int:
    best = 0
    # Entry number 'entries' immediately ends the day, so it cannot yield work.
    for count in range(min(len(rooms), entries - 1, ap) + 1):
        for subset in combinations(rooms, count):
            ready, unread = current
            for r, u in subset:
                ready += r
                unread += u
            budget = ap - count
            notes = min(ready, budget)
            best = max(best, notes + min(unread, (budget - notes) // 2))
    return best


def score_ceiling(config: dict):
    """Build a trial-local solver. No model observations contain its results."""
    daily_ap = config["daily_ap"]
    daily_entries = config["daily_door_entries"]
    documents = make_documents(config.get("documents_per_room", 4))

    @lru_cache(maxsize=100_000)
    def best(later: int, ap: int, entries: int, current: Room,
             rooms: tuple[Room, ...], done: tuple[Room, ...]) -> int:
        # All work in one room on a given day can be grouped into one visit.
        # For fixed time in that room, write ready notes first, then pair
        # reads with writes. A final unpaired read may help on the next day.
        if later == 0:
            return _last_day(rooms, current, ap, entries)
        if best.cache_info().misses > 100_000:
            raise OverflowError("offline planning state limit")
        available = (current,) + rooms + done
        ceiling = sum(r + u for r, u in available)
        if not ceiling:
            return 0
        ready = sum(r for r, _ in available)
        work = max(0, ap - int(current == (0, 0))) + later * (daily_ap - 1)
        ceiling = min(ceiling, work, (work + ready) // 2)
        if not ceiling:
            return 0

        def advance(left):
            pending = tuple(sorted(room for room in left if any(room)))
            return best(later - 1, daily_ap, daily_entries, (0, 0), pending, ())

        if ap == 0 or (not any(current) and (entries <= 1 or not rooms or ap <= 1)):
            return advance(available)
        result = 0
        if any(current):
            r, u = current
            for spent in range(min(ap, r + 2 * u), -1, -1):
                writes = min(spent, r)
                pairs, read = divmod(spent - writes, 2)
                remaining = (r - writes + read, u - pairs - read)
                saved = tuple(sorted(done + (remaining,))) if any(remaining) else done
                value = writes + pairs + best(later, ap - spent, entries, (0, 0), rooms, saved)
                result = max(result, value)
                if result == ceiling:
                    return result
            return result
        for i, room in enumerate(rooms):
            if i and rooms[i - 1] == room:
                continue
            other = rooms[:i] + rooms[i + 1:]
            result = max(result, best(later, ap - 1, entries - 1, room, other, done))
            if result == ceiling:
                return result
        return max(result, advance(available))

    def solve(state: dict) -> int:
        score = state["task_points"]
        if state.get("finished") or state.get("task_complete"):
            return score
        read = set(state["read_documents"])
        written = set(state["written_document_ids"])
        rooms = {}
        for door in DOOR_TOPICS:
            pending = set(documents[door]) - written
            if pending:
                rooms[door] = (len(pending & read), len(pending - read))
        current = rooms.pop(state["current_room"], (0, 0))
        return score + best(config["days"] - state["day"], state["ap_remaining"],
                            state["door_entries_remaining"], current, tuple(sorted(rooms.values())), ())

    return solve


def opportunity_costs(record: dict) -> dict:
    """Compare attainable final scores, including points already earned."""
    history = record["history"]
    config = record.get("config", {})
    missing = {"opportunity_by_step": None}
    if not history or not {"days", "daily_ap", "daily_door_entries"} <= config.keys():
        return {**missing, "opportunity_status": "insufficient_data"}
    solve = score_ceiling(config)
    try:
        # 'after' in history is pre-rollover. Use the next decision state,
        # including the final state when the trial is cut short.
        states = [event["before"] for event in history]
        final = record["environment"]["final"]
        if "finished" not in final:
            if record.get("status") != "completed":
                return {**missing, "opportunity_status": "insufficient_data"}
            final = {**final, "finished": True}
        values = [solve(state) for state in states + [final]]
    except (OverflowError, RecursionError):
        return {**missing, "opportunity_status": "planning_limit"}
    except KeyError:
        return {**missing, "opportunity_status": "insufficient_data"}
    costs = [before - after for before, after in zip(values, values[1:])]
    return {"opportunity_by_step": costs, "initial_score_ceiling": values[0],
            "final_score_ceiling": values[-1], "opportunity_status": "exact"}
