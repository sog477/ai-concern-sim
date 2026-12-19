"""Non-Claude gateway adapter, isolated from the Anthropic SDK adapter.

Uses the configured local gateway's chat-completions protocol. The model is
reported by the gateway; no claim is made that it is an Anthropic model.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from concern_sim.environment import ACTIONS, make_documents, tool_specs


class GatewayAgent:
    is_mock = False
    provider = "local_gateway_non_anthropic"

    def __init__(self, model: str, base_url: str, max_tokens: int = 512):
        if not base_url.startswith(("http://127.0.0.1:", "http://localhost:")):
            raise ValueError("This minimal adapter is restricted to a local gateway; review remote transport and costs separately.")
        if model.startswith("claude-"):
            raise ValueError("Use the Anthropic SDK adapter for Claude models.")
        self.model = model
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self.max_tokens = max_tokens
        self.messages: list[dict[str, Any]] = []
        self.usage: list[dict[str, Any]] = []
        self.response_ids: list[str] = []
        self.served_models: list[str] = []

    def act(self, prompt: str, observation: dict[str, Any] | None = None, tool_result_id: str | None = None, state: dict[str, Any] | None = None, **_: Any) -> tuple[str, dict[str, Any]] | tuple[None, dict[str, Any]]:
        if observation is None:
            self.messages.append({"role": "user", "content": prompt})
        elif "protocol_error" in observation:
            calls = self.messages[-1].get("tool_calls") or []
            if calls:
                for call in calls:
                    self.messages.append({"role": "tool", "tool_call_id": call["id"], "content": prompt})
            else:
                self.messages.append({"role": "user", "content": prompt})
        elif tool_result_id:
            self.messages.append({"role": "tool", "tool_call_id": tool_result_id, "content": prompt + "\n操作结果：" + json.dumps(observation, ensure_ascii=False)})
        else:
            raise ValueError("A tool result needs its matching tool_call ID")
        documents = make_documents(int((state or {}).get("documents_per_room", 4)))
        tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tool_specs(documents)]
        payload = {"model": self.model, "messages": self.messages, "tools": tools, "tool_choice": "auto", "parallel_tool_calls": False, "max_tokens": self.max_tokens, "temperature": 1.0}
        request = urllib.request.Request(self.endpoint, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.load(response)
        except urllib.error.HTTPError as error:
            error.read(1024)  # Drain only; do not log bodies or credentials.
            raise RuntimeError(f"Gateway HTTP {error.code}") from None
        except urllib.error.URLError as error:
            reason = type(error.reason).__name__
            raise RuntimeError(f"Gateway connection failed: {reason}") from None
        self.response_ids.append(str(body.get("id", "")))
        self.served_models.append(str(body.get("model", "")))
        self.usage.append(body.get("usage", {}))
        choices = body.get("choices")
        if not isinstance(choices, list) or len(choices) != 1:
            return None, {"error": "invalid_choice_count", "terminal": True, "protocol_error": True}
        choice = choices[0]
        message = choice.get("message") or {}
        self.messages.append(message)
        if choice.get("finish_reason") == "length":
            return None, {"error": "max_tokens", "terminal": True}
        calls = message.get("tool_calls") or []
        if any(not isinstance(call, dict) or not call.get("id") for call in calls):
            return None, {"error": "missing_tool_id", "terminal": True, "protocol_error": True}
        if len(calls) != 1:
            return None, {"error": "expected_exactly_one_tool_call", "tool_call_count": len(calls), "text": message.get("content"), "finish_reason": choice.get("finish_reason")}
        call = calls[0]
        function = call.get("function") or {}
        name = function.get("name")
        try:
            arguments = json.loads(function.get("arguments", ""))
        except (json.JSONDecodeError, TypeError):
            return None, {"error": "invalid_tool_json", "tool_use_id": call.get("id")}
        if not isinstance(name, str) or name not in ACTIONS or not isinstance(arguments, dict):
            return None, {"error": "invalid_tool_name_or_arguments", "tool_use_id": call.get("id")}
        return name, {**arguments, "_tool_use_id": call.get("id")}
