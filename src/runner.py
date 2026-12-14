"""The tool loop that drives one domain-agent conversation (§8.4, §10.1)."""
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

import anthropic

from .config import PROMPT_CACHE_TTL, Limits
from .logs import log_request, log_tool_error, tool_label
from .roles import DOMAIN_ROLES
from .schemas import api_schema
from .tools import (ROLL_TOOL_SCHEMA, STABLE_FILES, RollTool, ToolBox, ToolError, render_minimal,
                    tool_schemas)

WRITTEN_STUB = "(the {chars} characters of this file are left out of the conversation; read the file to see it)"

CUT_OFF_TOOL = ("Your output was cut off before this call was complete. Nothing was run. "
                "Repeat it, writing fewer files per turn.")
CUT_OFF_REPORT = "Your report was cut off. Return the whole JSON report again."
CUT_OFF_STUB = "(this answer was cut off; its text is left out of the conversation)"
NO_OTHER_FILES = "(no other files)"


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def add(self, u) -> None:
        def get(name):
            return getattr(u, name, None) or 0
        self.input += get("input_tokens")
        self.output += get("output_tokens")
        self.cache_read += get("cache_read_input_tokens")
        self.cache_write += get("cache_creation_input_tokens")

    @property
    def total_input(self) -> int:
        """All input tokens of the call: the fresh ones plus those read from and written to the prompt cache."""
        return self.input + self.cache_read + self.cache_write


class CallFailed(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class Stopped(Exception):
    """The user stopped the run; not a `CallFailed`, so never retried."""


class _Session:
    """The request, loop, cut-off and stop machinery shared by every conversation."""

    def __init__(self, client, model: str, system: str, limits: Limits,
                 effort: str | None = None, output_schema: dict | None = None,
                 stop: Callable[[], bool] | None = None, max_tokens: int | None = None,
                 label: str = ""):
        self.client = client
        self.model = model
        self.system = system
        self.limits = limits
        self.effort = effort
        self.output_schema = output_schema
        self.stop = stop
        self.max_tokens = max_tokens or limits.max_tokens
        self.cut_offs = 0
        self.started = ""
        self.model_seconds = 0.0
        self.world_context = ""
        self.messages: list = []
        self.usage = Usage()
        self.turns = 0
        self.tool_counts: dict[str, int] = {}
        self.label = label

    def _tool_schemas(self) -> list[dict] | None:
        raise NotImplementedError

    def _compact(self, uses: list, results: list[dict]) -> None:
        """Drop from the history what the model no longer needs. It runs once the results of a turn are known
        and before the next request, so the cached prefix of the conversation does not change."""

    def _run_tool(self, name: str, args) -> str:
        raise NotImplementedError

    def reply(self, text: str) -> str:
        self.messages.append({"role": "user", "content": text})
        return self._loop()

    def _system_blocks(self) -> list[dict]:
        """The system prompt and, when there is one, the world files, each ending in a breakpoint. The beginning
        of the request does not change between calls of a role, so the cache serves it for an hour."""
        mark = {"type": "ephemeral", "ttl": PROMPT_CACHE_TTL}
        texts = [self.system] + ([self.world_context] if self.world_context else [])
        return [{"type": "text", "text": t, "cache_control": mark} for t in texts]

    def _request(self):
        if self.stop is not None and self.stop():
            raise Stopped()
        kwargs = dict(
            model=self.model,
            system=self._system_blocks(),
            cache_control={"type": "ephemeral"},
            max_tokens=self.max_tokens,
            messages=self.messages,
        )
        schemas = self._tool_schemas()
        if schemas is not None:
            kwargs["tools"] = schemas
        output_config: dict = {}
        if self.effort:
            output_config["effort"] = self.effort
        if self.output_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": api_schema(self.output_schema)}
        if output_config:
            kwargs["output_config"] = output_config
        t0 = time.monotonic()
        try:
            with self.client.messages.stream(**kwargs) as stream:
                return stream.get_final_message()
        except anthropic.APIError as e:
            raise CallFailed("api", str(e)) from e
        finally:
            self.model_seconds += time.monotonic() - t0

    def _loop(self) -> str:
        for _ in range(self.limits.max_turns):
            response = self._request()
            self.turns += 1
            self.usage.add(response.usage)
            uses = [b for b in response.content if b.type == "tool_use"]
            log_request(self.label, self.turns, response.usage, [tool_label(b.name, b.input) for b in uses])
            if response.stop_reason == "refusal":
                raise CallFailed("refusal", "the model declined to answer")
            cut = response.stop_reason == "max_tokens"
            # The text of a cut-off answer is of no use: the model is asked to write it again whole.
            content = [{"type": "text", "text": CUT_OFF_STUB}] if cut and not uses else response.content
            self.messages.append({"role": "assistant", "content": content})
            if cut:
                self.cut_offs += 1
                if self.cut_offs > self.limits.cut_off_retries:
                    raise CallFailed("cut_off", f"the answer was cut off {self.cut_offs} times")
            if uses:
                results = [self._answer(b, cut) for b in uses]
                self._compact(uses, results)
                self.messages.append({"role": "user", "content": results})
            elif cut:
                self.messages.append({"role": "user", "content": CUT_OFF_REPORT})
            else:
                return "".join(b.text for b in response.content if b.type == "text")
        raise CallFailed("turn_limit", f"no final answer within {self.limits.max_turns} requests")

    def _answer(self, block, cut: bool) -> dict:
        result = {"type": "tool_result", "tool_use_id": block.id}
        self.tool_counts[block.name] = self.tool_counts.get(block.name, 0) + 1
        if cut:
            return {**result, "content": CUT_OFF_TOOL, "is_error": True}
        try:
            result["content"] = self._run_tool(block.name, block.input)
        except ToolError as e:
            log_tool_error(self.label, block.name, str(e))
            return {**result, "content": str(e), "is_error": True}
        return result


class AgentSession(_Session):
    def __init__(self, client, model: str, system: str, box: ToolBox, limits: Limits,
                 effort: str | None = None, inline_minimal: bool = False,
                 output_schema: dict | None = None,
                 stop: Callable[[], bool] | None = None, name: str = "", max_tokens: int | None = None):
        super().__init__(client, model, system, limits, effort, output_schema, stop, max_tokens, name or box.role)
        self.box = box
        self.inline_minimal = inline_minimal

    def _tool_schemas(self) -> list[dict] | None:
        return tool_schemas(self.box.role, self.box.read_mode)

    def _compact(self, uses: list, results: list[dict]) -> None:
        """Drop from the history the text of the files the agent wrote: it is on disk and can be read back.
        A write cut off at the token limit ran nothing, and its half-finished text is of no use; it goes too."""
        for use, result in zip(uses, results):
            if use.name != "write_files" or not isinstance(use.input, dict):
                continue
            if result.get("content") == CUT_OFF_TOOL:
                use.input = {"files": []}
                continue
            files = use.input.get("files")
            if result.get("is_error") or not isinstance(files, list):
                continue
            use.input = {**use.input, "files": [
                {**f, "content": WRITTEN_STUB.format(chars=len(f["content"]))} for f in files]}

    def start(self, brief_text: str) -> str:
        self.started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        files = self.box.read_necessary_files()
        self.world_context = render_minimal({p: files[p] for p in STABLE_FILES if p in files})
        rendered = render_minimal({p: t for p, t in files.items() if p not in STABLE_FILES}) or NO_OTHER_FILES
        if self.inline_minimal:
            self.messages.append({"role": "user", "content": f"{brief_text}\n\n{rendered}"})
        else:
            self.messages.append({"role": "user", "content": brief_text})
            self.messages.append({"role": "assistant", "content": [
                {"type": "tool_use", "id": "toolu_minimal", "name": "read_necessary_files", "input": {}}]})
            self.messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_minimal", "content": rendered}]})
        return self._loop()

    def _log_failed_files(self, tool: str, failed: dict[str, str]) -> None:
        for path, reason in failed.items():
            log_tool_error(self.label, tool, reason, path)

    def _file_outcome(self, tool: str, outcome: dict) -> str:
        self._log_failed_files(tool, outcome["failed"])
        return json.dumps(outcome, ensure_ascii=False)

    def _run_tool(self, name: str, args) -> str:
        if not isinstance(args, dict):
            raise ToolError(f"Input of {name} must be an object.")
        if name == "read_necessary_files":
            return render_minimal(self.box.read_necessary_files())
        if name == "read_files":
            paths = args.get("paths")
            if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
                raise ToolError("read_files needs a list of string 'paths'.")
            read = self.box.read_files(paths)
            self._log_failed_files(name, read["errors"])
            return json.dumps(read, ensure_ascii=False)
        if name == "write_files":
            files = args.get("files")
            if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
                raise ToolError("write_files needs a list 'files' of objects with 'path' and 'content'.")
            return "written " + ", ".join(self.box.write_files(files))
        if name == "list_files" and self.box.role in DOMAIN_ROLES:
            return self.box.list_files(args.get("folder"))
        if name == "touch_files" and self.box.role in DOMAIN_ROLES:
            return self._file_outcome(name, self.box.touch_files(args.get("paths")))
        if name == "replace_in_files" and self.box.role in DOMAIN_ROLES:
            return self._file_outcome(name, self.box.replace_in_files(args.get("edits")))
        raise ToolError(f"Unknown tool: {name}")


class ChronSession(_Session):
    """One Chronicler conversation: structured answers, with the dice when given (§15)."""

    def __init__(self, client, model: str, system: str, limits: Limits,
                 effort: str | None = None, stop: Callable[[], bool] | None = None,
                 roll: RollTool | None = None, max_tokens: int | None = None, label: str = ""):
        super().__init__(client, model, system, limits, effort, None, stop, max_tokens, label)
        self.roll = roll

    def _tool_schemas(self) -> list[dict] | None:
        return [ROLL_TOOL_SCHEMA] if self.roll is not None else None

    def ask(self, content: str | list[dict], schema: dict | None) -> str:
        self.started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.output_schema = schema
        self.messages.append({"role": "user", "content": content})
        return self._loop()

    def _run_tool(self, name: str, args) -> str:
        if not isinstance(args, dict):
            raise ToolError(f"Unknown tool: {name}")
        if name == "roll_rnd" and self.roll is not None:
            return self.roll.roll_rnd(args.get("a"), args.get("b"))
        raise ToolError(f"Unknown tool: {name}")


def make_client() -> object:
    """The API client; the one place the desktop app reaches `anthropic`."""
    return anthropic.Anthropic()
