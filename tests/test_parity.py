"""Every API operation and query parameter is reachable from a tool.

tests/openapi.json is generated from the API's source by the openapi-sync
workflow. Each tool runs with every argument set against a recording client;
whatever the spec has and no tool sends must be listed here with a reason.
"""

import json
import re
import types
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

import pytest
from fastmcp import Context
from fastmcp.server.elicitation import AcceptedElicitation
from pydantic import BaseModel

from reportmate_mcp import admin, server

SPEC = json.loads((Path(__file__).parent / "openapi.json").read_text())

EXCLUDED = {
    ("GET", "/"): "service banner",
    ("GET", "/api/v1/auth/config"): "client sign-in bootstrap; credentials come from the environment",
    ("GET", "/api/v1/health"): "covered by /health/ready",
    ("GET", "/api/v1/health/live"): "covered by /health/ready",
    ("GET", "/api/v1/negotiate"): "returns a connection token, which must not enter a transcript",
    ("POST", "/api/v1/events"): "device check-in; an agent must not submit device data",
    ("POST", "/api/v1/admin/api-keys"): "returns a new secret, which must not enter a transcript",
    ("DELETE", "/api/v1/admin/api-keys/{key_id}"): "credential management stays with the CLI",
    ("PUT", "/api/v1/settings"): "needs the internal secret, which this server never holds",
    ("GET", "/api/v1/settings/inventory/discover"): "needs the internal secret",
}

# Argument values that reach every branch of a tool with more than one endpoint.
VARIANTS = {
    "module_report": [{"module": m, "full": False} for m in server.MODULES]
    + [{"module": "installs", "full": True}],
    "dashboard_insights": [{"card": ""}, {"card": "osCurrency"}],
    "get_device_log": [{"tool": ""}, {"tool": "installs"}],
    "search_devices": [{"query": ""}],
    "report_filter_values": [
        {"report": r, "scope": server.Scope(include_archived=True)} for r in server._FILTER_PATHS
    ]
    + [
        {"report": r, "scope": server.Scope(platform="macos", include_archived=True)}
        for r in server._PLATFORM_FILTERS
    ]
    + [{"report": r} for r in server._SCOPED_FILTERS],
}
VARIANTS["reset_usage_baseline"] = [{"preview": False}]
APPLICATION_SCOPED = {"installed_applications", "application_usage", "application_distribution"}


class Operator:
    async def elicit(self, message, response_type=None):
        return AcceptedElicitation(data="Yes")


def sample(hint: Any) -> Any:
    if hint is Context:
        return Operator()
    origin, args = get_origin(hint), get_args(hint)
    if origin in (Union, types.UnionType):
        return sample(next(a for a in args if a is not type(None)))
    if origin is Literal:
        return args[-1]
    if origin is list:
        return [sample(args[0])]
    if isinstance(hint, type) and issubclass(hint, BaseModel):
        return hint(**{k: sample(f.annotation) for k, f in hint.model_fields.items()})
    return {str: "x", int: 1, float: 1.0, bool: True}[hint]


@pytest.fixture
async def sent(monkeypatch) -> set[tuple[str, str, str]]:
    """(method, path, parameter) for every request the tools make."""
    out: set[tuple[str, str, str]] = set()

    class Recorder:
        async def request(self, method, path, params=None, json=None):
            out.add((method, path, ""))
            out.update((method, path, name) for name in params or {})
            return {"devices": []}

        async def get(self, path, params=None):
            return await self.request("GET", path, params)

        async def get_text(self, path, params=None):
            await self.request("GET", path, params)
            return ""

    monkeypatch.setattr(server, "client", lambda: Recorder())
    read_tools = [getattr(server, t.name) for t in await server.mcp.list_tools()]
    for fn in read_tools + [fn for fn, _ in admin.TOOLS]:
        hints = {k: v for k, v in get_type_hints(fn).items() if k != "return"}
        args = {name: sample(hint) for name, hint in hints.items()}
        if fn.__name__ in APPLICATION_SCOPED:
            args["scope"].inventory_states = []
        for variant in VARIANTS.get(fn.__name__, [{}]):
            await fn(**args | variant)
    return out


def operations():
    for path, item in SPEC["paths"].items():
        for method, op in item.items():
            yield method.upper(), path, op


def literal_first(path: str) -> tuple[int, str]:
    return path.count("{"), path


def resolve(path: str) -> str | None:
    """The spec path a concrete request path belongs to, literal paths first."""
    for template in sorted(SPEC["paths"], key=literal_first):
        if re.fullmatch(re.sub(r"\\{[^}]+\\}", "[^/]+", re.escape(template)), path):
            return template
    return None


async def test_every_operation_and_parameter_is_covered(sent):
    reached = {(m, resolve(p), name) for m, p, name in sent}
    missing = []
    for method, path, op in operations():
        if (method, path) in EXCLUDED:
            continue
        if (method, path, "") not in reached:
            missing.append(f"{method} {path}")
            continue
        missing += [
            f"{method} {path} ?{p['name']}"
            for p in op.get("parameters", [])
            if p["in"] == "query" and (method, path, p["name"]) not in reached
        ]
    assert not missing, "add a tool or argument, or exclude with a reason:\n" + "\n".join(missing)


async def test_tools_send_only_documented_requests(sent):
    known = {
        (method, path, name)
        for method, path, op in operations()
        for name in ["", *(p["name"] for p in op.get("parameters", []) if p["in"] == "query")]
    }
    unknown = {(m, p, n) for m, p, n in sent if (m, resolve(p), n) not in known}
    assert not unknown


def test_exclusions_are_real_operations():
    assert set(EXCLUDED) <= {(m, p) for m, p, _ in operations()}
