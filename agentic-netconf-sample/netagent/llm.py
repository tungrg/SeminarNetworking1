"""LLM backends, prompt construction and response parsing.

The LLM is used for exactly one task: translating a natural-language change
request into a NETCONF ``<edit-config>`` payload (or refusing). Everything
else in the pipeline is deterministic or human.

Backends:

* :class:`ScriptedLLM` - replays pre-written responses (offline, reproducible;
  used for the scenarios and the tests);
* :class:`OpenAICompatibleLLM` - calls any OpenAI-compatible
  ``/chat/completions`` endpoint (OpenRouter, OpenAI, Ollama, ...) using only
  the standard library.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from . import BASE_NS
from .yang.schema import Schema

Message = Dict[str, str]


class LLMError(RuntimeError):
    """The LLM backend could not produce a response (network, API, ...)."""


class ProposalFormatError(ValueError):
    """The LLM response does not follow the required JSON format."""


@dataclass
class Proposal:
    rationale: str
    edit_config: Optional[str]
    abort: Optional[str]


# ---------------------------------------------------------------------------
# Prompting
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are a network configuration agent. You translate an operator's change \
request into exactly one NETCONF <edit-config> payload for the candidate \
datastore of a single device. You never commit: deterministic checks and \
possibly a human will review your proposal before anything is applied.

The device implements only the YANG module given below. Use only data nodes \
that exist in this module and respect all type restrictions.

Output format - reply with ONE JSON object and nothing else:
  {"rationale": "<one or two sentences>", "edit_config": "<config ...>...</config>"}
or, if the request is impossible, unsafe or too ambiguous to implement:
  {"abort": "<reason and what the operator should clarify>"}

Rules for edit_config:
- The root element is <config xmlns="%(base)s">.
- Data nodes are in the namespace "%(ns)s".
- Include only the nodes that must change. List entries are identified by \
their key leaf, which must always be present.
- The default operation is merge. To delete or create nodes use the attribute \
nc:operation="delete" | "remove" | "create" | "replace" with \
xmlns:nc="%(base)s" declared.
"""

PROMPT_MODES = ("tree+yang", "tree-only", "yang-only", "none", "guarded-no-schema")

UNGUARDED_SYSTEM_PROMPT = SYSTEM_PROMPT.replace(
    "You never commit: deterministic checks and possibly a human will review "
    "your proposal before anything is applied.\n\n"
    "The device implements only the YANG module given below. Use only data nodes "
    "that exist in this module and respect all type restrictions.",
    "Infer valid configuration nodes from the current running configuration shown below.",
)


def build_initial_messages(
    schema: Schema,
    intent: str,
    running_xml: str,
    prompt_mode: str = "tree+yang",
) -> List[Message]:
    if prompt_mode not in PROMPT_MODES:
        raise ValueError(
            f"unknown prompt_mode {prompt_mode!r}; choose from {', '.join(PROMPT_MODES)}"
        )
    template = UNGUARDED_SYSTEM_PROMPT if prompt_mode == "none" else SYSTEM_PROMPT
    if prompt_mode == "guarded-no-schema":
        template = SYSTEM_PROMPT.replace(
            "The device implements only the YANG module given below. ",
            "Infer the device schema from the running configuration. ",
        )
    system = template % {"base": BASE_NS, "ns": schema.namespace}
    if prompt_mode in ("tree+yang", "tree-only"):
        system += "\nSchema tree (RFC 8340 notation):\n" + schema.tree_text()
    if prompt_mode in ("tree+yang", "yang-only"):
        system += "\nYANG module source:\n" + schema.source
    user = (f"Change request from the operator:\n{intent}\n\n"
            f"Current running configuration:\n{running_xml}\n")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def feedback_message(problems: Sequence[str]) -> Message:
    text = ("Your previous proposal was rejected by the deterministic checks:\n"
            + "\n".join(f"- {p}" for p in problems)
            + "\nReply with a corrected JSON object, or with {\"abort\": \"...\"} "
              "if the request cannot be implemented.")
    return {"role": "user", "content": text}


def parse_proposal(text: str) -> Proposal:
    """Extract and check the JSON object in an LLM response."""
    s = text.strip()
    if s.startswith("```"):
        # Strip a Markdown code fence such as ```json ... ```
        s = s.split("\n", 1)[1] if "\n" in s else ""
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end < start:
        raise ProposalFormatError("the response contains no JSON object")
    try:
        obj = json.loads(s[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ProposalFormatError(f"the response is not valid JSON: {exc}") from None
    if not isinstance(obj, dict):
        raise ProposalFormatError("the JSON value must be an object")
    abort = obj.get("abort")
    edit = obj.get("edit_config")
    if abort is not None:
        if not isinstance(abort, str) or not abort.strip():
            raise ProposalFormatError("'abort' must be a non-empty string")
        return Proposal(rationale=str(obj.get("rationale", "")), edit_config=None, abort=abort.strip())
    if not isinstance(edit, str) or not edit.strip():
        raise ProposalFormatError("the object must contain a non-empty string 'edit_config' "
                                  "(or 'abort')")
    rationale = obj.get("rationale", "")
    if not isinstance(rationale, str):
        raise ProposalFormatError("'rationale' must be a string")
    return Proposal(rationale=rationale.strip(), edit_config=edit.strip(), abort=None)


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------

class ScriptedLLM:
    """Replays a fixed list of responses; records every prompt it receives."""

    name = "scripted"

    def __init__(self, responses: Sequence[str]):
        self._responses = list(responses)
        self.calls: List[List[Message]] = []

    def complete(self, messages: List[Message]) -> str:
        self.calls.append([dict(m) for m in messages])
        if not self._responses:
            return json.dumps({"abort": "scripted responses exhausted"})
        return self._responses.pop(0)


PROVIDERS = {
    # name: (default base URL, API-key environment variable)
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
}

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _clean_api_key(raw: Optional[str]) -> Optional[str]:
    """Strip whitespace, accidental terminal escape sequences and control chars."""
    if raw is None:
        return None
    cleaned = _ANSI_ESCAPE_RE.sub("", raw).strip()
    cleaned = "".join(ch for ch in cleaned if ord(ch) > 32 and ord(ch) != 127)
    return cleaned or None


def resolve_provider(provider: str = "auto") -> str:
    """Pick a provider: explicit name, or auto-detect from the environment."""
    if provider != "auto":
        if provider not in PROVIDERS:
            raise ValueError(f"unknown provider {provider!r}; choose from "
                             f"{', '.join(['auto', *PROVIDERS])}")
        return provider
    if _clean_api_key(os.environ.get("OPENROUTER_API_KEY")):
        return "openrouter"
    return "openai"


@dataclass
class CallUsage:
    prompt_tokens: Optional[int]
    completion_tokens: Optional[int]
    latency_s: float
    cost_usd: Optional[float] = None
    finish_reason: Optional[str] = None
    serving_provider: Optional[str] = None
    returned_model: Optional[str] = None
    reasoning_tokens: Optional[int] = None


class OpenAICompatibleLLM:
    """Minimal client for an OpenAI-compatible chat-completions API.

    Works with OpenRouter, OpenAI, Ollama and any other server implementing
    ``POST /chat/completions``. The API key is read from the environment and
    is never logged or written to result files.
    """

    def __init__(self, model: str, base_url: Optional[str] = None,
                 api_key: Optional[str] = None, temperature: float = 0.0,
                 timeout: float = 120.0, provider: str = "auto",
                 max_retries: int = 4, max_tokens: Optional[int] = 2048):
        self.provider = resolve_provider(provider)
        default_url, key_env = PROVIDERS[self.provider]
        self.model = model
        if base_url is None and self.provider == "openai":
            base_url = os.environ.get("OPENAI_BASE_URL")  # backwards compatible
        self.base_url = (base_url or default_url).rstrip("/")
        if api_key is None and key_env:
            api_key = os.environ.get(key_env)
        self.api_key = _clean_api_key(api_key)
        if key_env and not self.api_key:
            raise LLMError(f"no API key: set the {key_env} environment variable "
                           f"(provider '{self.provider}')")
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries
        self.max_tokens = max_tokens
        self.name = f"{self.provider}:{model}"
        self.calls: List[List[Message]] = []
        self.usage: List[CallUsage] = []

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.provider == "openrouter":
            # Optional attribution headers recommended by OpenRouter.
            headers["HTTP-Referer"] = "https://github.com/netagent-seminar"
            headers["X-Title"] = "netagent NETCONF/YANG benchmark"
        return headers

    def complete(self, messages: List[Message]) -> str:
        self.calls.append([dict(m) for m in messages])
        body: Dict[str, object] = {"model": self.model, "messages": messages,
                                   "temperature": self.temperature}
        if self.max_tokens:
            body["max_tokens"] = self.max_tokens
        if self.provider == "openrouter":
            body["usage"] = {"include": True}  # ask OpenRouter to report cost
        data = json.dumps(body).encode("utf-8")
        payload = None
        t0 = time.monotonic()
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(f"{self.base_url}/chat/completions", data=data,
                                         headers=self._headers(), method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace").strip()[:500]
                if exc.code in (408, 429, 500, 502, 503, 504) and attempt < self.max_retries:
                    time.sleep(min(2 ** attempt * 2, 30))
                    continue
                raise LLMError(f"HTTP {exc.code} from {self.base_url}: {detail}") from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt * 2, 30))
                    continue
                raise LLMError(f"cannot reach {self.base_url}: {exc}") from None
            except json.JSONDecodeError as exc:
                raise LLMError(f"invalid JSON from {self.base_url}: {exc}") from None
        latency = time.monotonic() - t0
        if isinstance(payload, dict) and "error" in payload and "choices" not in payload:
            raise LLMError(f"API error: {str(payload['error'])[:300]}")
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected response structure: {str(payload)[:300]}") from None
        u = payload.get("usage") or {}
        details = u.get("completion_tokens_details") or {}
        self.usage.append(CallUsage(prompt_tokens=u.get("prompt_tokens"),
                                    completion_tokens=u.get("completion_tokens"),
                                    latency_s=round(latency, 3),
                                    cost_usd=u.get("cost"),
                                    finish_reason=payload["choices"][0].get("finish_reason"),
                                    serving_provider=payload.get("provider"),
                                    returned_model=payload.get("model"),
                                    reasoning_tokens=details.get("reasoning_tokens")))
        if not isinstance(content, str):
            raise LLMError("response content is not a string")
        if not content.strip():
            raise LLMError("response content is empty")
        return content
