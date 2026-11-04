"""LLM backends, prompt construction and response parsing.

The LLM is used for exactly one task: translating a natural-language change
request into a NETCONF ``<edit-config>`` payload (or refusing). Everything
else in the pipeline is deterministic or human.

Backends:

* :class:`ScriptedLLM` - replays pre-written responses (offline, reproducible;
  used for the scenarios and the tests);
* :class:`OpenAICompatibleLLM` - calls any OpenAI-compatible
  ``/chat/completions`` endpoint using only the standard library.
"""

from __future__ import annotations

import json
import os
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


def build_initial_messages(schema: Schema, intent: str, running_xml: str) -> List[Message]:
    system = SYSTEM_PROMPT % {"base": BASE_NS, "ns": schema.namespace}
    system += "\nSchema tree (RFC 8340 notation):\n" + schema.tree_text()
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


class OpenAICompatibleLLM:
    """Minimal client for an OpenAI-compatible chat-completions API."""

    def __init__(self, model: str, base_url: Optional[str] = None,
                 api_key: Optional[str] = None, temperature: float = 0.0,
                 timeout: float = 120.0):
        self.model = model
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL")
                         or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY")
        self.temperature = temperature
        self.timeout = timeout
        self.name = f"openai-compatible:{model}"
        self.calls: List[List[Message]] = []

    def complete(self, messages: List[Message]) -> str:
        self.calls.append([dict(m) for m in messages])
        body = json.dumps({"model": self.model, "messages": messages,
                           "temperature": self.temperature}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=body,
                                     headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise LLMError(f"HTTP {exc.code} from {self.base_url}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"cannot reach {self.base_url}: {exc}") from None
        except json.JSONDecodeError as exc:
            raise LLMError(f"invalid JSON from {self.base_url}: {exc}") from None
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected response structure: {str(payload)[:300]}") from None
        if not isinstance(content, str):
            raise LLMError("response content is not a string")
        return content

