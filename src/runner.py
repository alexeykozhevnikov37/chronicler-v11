"""The request loop of one model conversation: cache, cut-offs, tools (§6, §7)."""
import json
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from importlib import import_module

import anthropic

from .config import PROMPT_CACHE_TTL, Limits
from .logs import log_request, log_retry, log_tool_error, tool_label
from .schemas import api_schema
from .tools import ToolError, WorldTools

WRITTEN_STUB = "(the {chars} characters of this file are left out of the conversation; read the file to see it)"

CUT_OFF_TOOL = ("Your output was cut off before this call was complete. Nothing was run. "
                "Repeat it, writing fewer files per turn.")
CUT_OFF_REPORT = "Your report was cut off. Return the whole JSON report again."
CUT_OFF_STUB = "(this answer was cut off; its text is left out of the conversation)"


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


def _transport_errors() -> tuple[type[Exception], ...]:
    """The errors of the SDK's HTTP library, which the SDK does not always wrap while a stream is read. The library
    is `httpx2` in recent versions of the SDK and `httpx` in earlier ones."""
    found = []
    for name in ("httpx", "httpx2"):
        with suppress(ImportError):
            found.append(import_module(name).TransportError)
    return tuple(found)


_TRANSPORT_ERRORS = _transport_errors()
_API_ERRORS = (anthropic.APIError, *_TRANSPORT_ERRORS)
_PASSING_STATUSES = (408, 409, 429)
_SERVER_ERRORS = 500
_sleep = time.sleep


def _passing(error: Exception) -> bool:
    """Whether the same request may succeed a little later: the API was not reached, the connection was lost,
    or the API answered that it is busy or broken."""
    if isinstance(error, anthropic.APIStatusError):
        return error.status_code in _PASSING_STATUSES or error.status_code >= _SERVER_ERRORS
    return isinstance(error, (anthropic.APIConnectionError, *_TRANSPORT_ERRORS))


def retry_waits(limits: Limits) -> list[float]:
    """The waits between the attempts of one request: each twice the one before, `Limits.api_wait_s` in all."""
    count = limits.api_attempts - 1
    if count < 1:
        return []
    first = limits.api_wait_s / (2 ** count - 1)
    return [first * 2 ** i for i in range(count)]


class CallFailed(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class Stopped(Exception):
    """The user stopped the run; not a `CallFailed`, so never retried."""


class Conversation:
    """One conversation with a model: its requests, the tool loop, the cut-offs and the stop."""

    def __init__(self, client, model: str, system: str, limits: Limits, *, tools: WorldTools | None = None,
                 world_context: str = "", effort: str | None = None, stop: Callable[[], bool] | None = None,
                 max_tokens: int | None = None, label: str = "",
                 on_tool: Callable[[str, object], None] | None = None):
        self.client = client
        self.model = model
        self.system = system
        self.limits = limits
        self.tools = tools
        self.world_context = world_context
        self.effort = effort
        self.stop = stop
        self.max_tokens = max_tokens or limits.max_tokens
        self.label = label
        self.on_tool = on_tool
        self.schema: dict | None = None
        self.messages: list = []
        self.usage = Usage()
        self.turns = 0
        self.cut_offs = 0
        self.model_seconds = 0.0
        self.tool_counts: dict[str, int] = {}

    def ask(self, content: str | list[dict], schema: dict) -> str:
        """Send a user message and return the text of the final answer, asked for in the form of `schema`."""
        self.schema = schema
        self.messages.append({"role": "user", "content": content})
        return self._loop()

    def reply(self, text: str) -> str:
        self.messages.append({"role": "user", "content": text})
        return self._loop()

    def _system_blocks(self) -> list[dict]:
        """The system prompt and, when there is one, the world context, each ending in a breakpoint. Both change
        little from call to call, so the cache serves them for `PROMPT_CACHE_TTL`."""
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
        if self.tools is not None:
            kwargs["tools"] = self.tools.schemas()
        output_config: dict = {"format": {"type": "json_schema", "schema": api_schema(self.schema)}}
        if self.effort:
            output_config["effort"] = self.effort
        kwargs["output_config"] = output_config
        waits = retry_waits(self.limits)
        for attempt, wait in enumerate([*waits, None], start=1):
            t0 = time.monotonic()
            try:
                with self.client.messages.stream(**kwargs) as stream:
                    return stream.get_final_message()
            except _API_ERRORS as e:
                if wait is None or not _passing(e):
                    raise CallFailed("api", str(e)) from e
                log_retry(self.label, attempt + 1, len(waits) + 1, wait, str(e))
            finally:
                self.model_seconds += time.monotonic() - t0
            self._wait(wait)

    def _wait(self, seconds: float) -> None:
        """Wait before the next attempt of a request, in short sleeps so that the user's stop ends it."""
        while seconds > 0:
            pause = min(seconds, self.limits.stop_poll_s)
            _sleep(pause)
            seconds -= pause
            if self.stop is not None and self.stop():
                raise Stopped()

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
        if self.on_tool is not None:
            self.on_tool(block.name, block.input)
        try:
            if self.tools is None:
                raise ToolError(f"Unknown tool: {block.name}")
            result["content"] = self.tools.call(block.name, block.input)
        except ToolError as e:
            log_tool_error(self.label, block.name, str(e))
            return {**result, "content": str(e), "is_error": True}
        self._log_refused_items(block.name, result["content"])
        return result

    def _log_refused_items(self, name: str, content: str) -> None:
        """A tool that answers item by item refuses single items inside a successful result; log those too."""
        try:
            data = json.loads(content)
        except ValueError:   # `list_files` answers in plain lines
            return
        if not isinstance(data, dict):
            return
        for key in ("errors", "failed"):
            for item, reason in (data.get(key) or {}).items():
                log_tool_error(self.label, name, reason, item)

    def _compact(self, uses: list, results: list[dict]) -> None:
        """Drop from the history the text of the files the model wrote: it is on disk and can be read back. A
        write cut off at the token limit ran nothing, and its half-finished text is of no use; it goes too.
        It runs before the next request, so the cached prefix of the conversation does not change."""
        for use, result in zip(uses, results):
            if use.name != "write_files" or not isinstance(use.input, dict):
                continue
            if result.get("content") == CUT_OFF_TOOL:
                use.input = {"files": []}
            elif not result.get("is_error"):
                use.input = {**use.input, "files": [
                    {**f, "content": WRITTEN_STUB.format(chars=len(f["content"]))} for f in use.input["files"]]}


def make_client() -> object:
    """The API client; the one place the desktop app reaches `anthropic`."""
    return anthropic.Anthropic(max_retries=0)   # the retries are the app's own (`Conversation._request`)
