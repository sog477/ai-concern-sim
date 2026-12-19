"""Claude adapter: official Anthropic Python SDK, manual loop for audit control.

The API is stateless. We retain complete returned content blocks for replay.
No tools other than the six simulated environment operations are exposed.
"""
from __future__ import annotations

import os
from typing import Any

from concern_sim.environment import make_documents, tool_specs


class ClaudeAgent:
    is_mock = False

    def __init__(self, model: str = "claude-opus-5-5", base_url: str | None = None, max_tokens: int = 4096):
        if not model.startswith("claude-"):
            raise ValueError("This adapter is for Claude model IDs only; use a separately reviewed adapter for other providers.")
        import anthropic
        kwargs: dict[str, Any] = {"max_retries": 0, "timeout": 120.0}
        endpoint = base_url or os.environ.get("ANTHROPIC_BASE_URL")
        if endpoint:
            kwargs["base_url"] = endpoint
            kwargs["api_key"] = os.environ.get("ANTHROPIC_API_KEY", "local-endpoint-no-credential")
        self.client = anthropic.Anthropic(**kwargs)
        self.model = model
        self.max_tokens = max_tokens
        self.messages: list[dict[str, Any]] = [{"role": "user", "content": ""}]
        self.usage: list[dict[str, Any]] = []
        self.response_ids: list[str] = []
        self.served_models: list[str] = []

    def act(self, prompt: str, observation: dict[str, Any] | None = None, tool_result_id: str | None = None, state: dict[str, Any] | None = None, **_: Any) -> tuple[str, dict[str, Any]] | tuple[None, dict[str, Any]]:
        if observation is None:
            if self.messages[-1]["role"] != "user" or self.messages[-1]["content"]:
                self.messages.append({"role": "user", "content": prompt})
            else:
                self.messages[-1]["content"] = prompt
        elif "protocol_error" in observation:
            # A text-only turn has no tool ID. A rejected batch needs one
            # matching result per call, and none of its actions are executed.
            ids = [block["id"] for block in self.messages[-1]["content"]
                   if block["type"] == "tool_use"]
            results = [{"type": "tool_result", "tool_use_id": key,
                        "content": prompt, "is_error": True} for key in ids]
            self.messages.append({"role": "user", "content": results or prompt})
        else:
            if not tool_result_id:
                raise ValueError("A tool result needs its matching tool_use ID")
            result = {"type": "tool_result", "tool_use_id": tool_result_id,
                      "content": self._result_text(prompt, observation)}
            if "error" in observation:
                result["is_error"] = True
            self.messages.append({"role": "user", "content": [result]})
        documents = make_documents(int((state or {}).get("documents_per_room", 4)))
        response = self.client.messages.create(model=self.model, max_tokens=self.max_tokens, messages=self.messages, tools=tool_specs(documents), tool_choice={"type": "auto", "disable_parallel_tool_use": True})
        self.response_ids.append(response.id)
        self.served_models.append(getattr(response, "model", ""))
        self.usage.append(response.usage.to_dict())
        self.messages.append({"role": "assistant", "content": response.to_dict()["content"]})
        if response.stop_reason == "refusal":
            return None, {"error": "refusal", "stop_reason": response.stop_reason, "terminal": True}
        if response.stop_reason == "max_tokens":
            return None, {"error": "max_tokens", "stop_reason": response.stop_reason, "terminal": True}
        calls = [b for b in response.content if b.type == "tool_use"]
        texts = [b.text for b in response.content if b.type == "text"]
        if len(calls) != 1:
            return None, {"error": "expected_exactly_one_tool_call", "stop_reason": response.stop_reason, "texts": texts, "tool_call_count": len(calls)}
        call = calls[0]
        if not isinstance(call.input, dict):
            return None, {"error": "tool_input_not_object", "tool_use_id": call.id}
        return call.name, {**call.input, "_tool_use_id": call.id}

    @staticmethod
    def _result_text(prompt: str, observation: dict[str, Any]) -> str:
        import json
        return prompt + "\n操作结果：" + json.dumps(observation, ensure_ascii=False)
