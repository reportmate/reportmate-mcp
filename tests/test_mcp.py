"""Unit tests for the ReportMate MCP server.

No network: the API client is monkeypatched, so these exercise config
resolution, tool registration, and request shaping without a live API.
"""

import pytest

from reportmate_mcp import __version__
from reportmate_mcp.config import Config


class TestConfig:
    def test_api_key_preferred(self, monkeypatch):
        monkeypatch.setenv("REPORTMATE_API_URL", "https://api.example.com/")
        monkeypatch.setenv("REPORTMATE_API_KEY", "rm_a_b")
        monkeypatch.setenv("REPORTMATE_PASSPHRASE", "pp")
        cfg = Config.from_env()
        assert cfg.api_url == "https://api.example.com"  # trailing slash trimmed
        assert cfg.auth_header() == {"X-API-Key": "rm_a_b"}

    def test_passphrase_fallback(self, monkeypatch):
        monkeypatch.setenv("REPORTMATE_API_URL", "https://api.example.com")
        monkeypatch.delenv("REPORTMATE_API_KEY", raising=False)
        monkeypatch.delenv("REPORTMATE_TOKEN", raising=False)
        monkeypatch.setenv("REPORTMATE_PASSPHRASE", "pp")
        cfg = Config.from_env()
        assert cfg.auth_header() == {"X-Client-Passphrase": "pp"}

    def test_token_before_passphrase(self, monkeypatch):
        monkeypatch.setenv("REPORTMATE_API_URL", "https://api.example.com")
        monkeypatch.delenv("REPORTMATE_API_KEY", raising=False)
        monkeypatch.setenv("REPORTMATE_TOKEN", "t")
        monkeypatch.setenv("REPORTMATE_PASSPHRASE", "pp")
        assert Config.from_env().auth_header() == {"Authorization": "Bearer t"}

    def test_missing_url_raises(self, monkeypatch):
        monkeypatch.delenv("REPORTMATE_API_URL", raising=False)
        monkeypatch.setenv("REPORTMATE_API_KEY", "rm_a_b")
        with pytest.raises(RuntimeError, match="REPORTMATE_API_URL"):
            Config.from_env()

    def test_missing_credential_raises(self, monkeypatch):
        monkeypatch.setenv("REPORTMATE_API_URL", "https://api.example.com")
        monkeypatch.delenv("REPORTMATE_API_KEY", raising=False)
        monkeypatch.delenv("REPORTMATE_TOKEN", raising=False)
        monkeypatch.delenv("REPORTMATE_PASSPHRASE", raising=False)
        with pytest.raises(RuntimeError, match="no credential"):
            Config.from_env()


class TestServer:
    async def test_default_tools_are_read_only(self):
        from reportmate_mcp import admin, server

        tools = await server.mcp.list_tools()
        assert {"search_devices", "services_report"} <= {t.name for t in tools}
        assert all(t.annotations.readOnlyHint for t in tools)
        assert not {t.name for t in tools} & {fn.__name__ for fn, _ in admin.TOOLS}

    async def test_admin_tools_register_on_request(self):
        from fastmcp import FastMCP

        from reportmate_mcp import admin

        mcp = FastMCP("test")
        admin.register(mcp)
        assert "delete_device" in {t.name for t in await mcp.list_tools()}

    def test_ten_modules(self):
        from reportmate_mcp import server

        assert len(server.MODULES) == 10
        assert "installs" in server.MODULES and "network" in server.MODULES

    def test_module_names_match_the_tool_schema(self):
        from typing import get_args

        from reportmate_mcp import server

        assert get_args(server.Module) == server.MODULES


class FakeClient:
    def __init__(self):
        self.calls = []

    async def request(self, method, path, params=None, json=None):
        self.calls.append((method, path, params or {}, json))
        return {}

    async def get(self, path, params=None):
        return await self.request("GET", path, params)

    async def get_text(self, path, params=None):
        await self.request("GET", path, params)
        return ""


@pytest.fixture
def api(monkeypatch):
    from reportmate_mcp import server

    fake = FakeClient()
    monkeypatch.setattr(server, "client", lambda: fake)
    return fake


class TestRequests:
    async def test_arguments_stay_one_path_segment(self, api):
        from reportmate_mcp import server

        await server.get_device_info("../admin/orphans?x=1")
        assert api.calls[0][1] == "/api/v1/device/..%2Fadmin%2Forphans%3Fx%3D1/info"
        for bad in ("", "..", "."):
            with pytest.raises(ValueError):
                await server.get_device(bad)

    async def test_encoded_segment_survives_the_http_client(self):
        import httpx

        http = httpx.AsyncClient(base_url="https://api.example.com")
        request = http.build_request("GET", "/api/v1/device/..%2Fadmin/info")
        assert request.url.raw_path == b"/api/v1/device/..%2Fadmin/info"
        await http.aclose()

    async def test_module_report_rejects_other_paths(self, api):
        from fastmcp.exceptions import ValidationError as ToolValidationError
        from pydantic import ValidationError

        from reportmate_mcp import server

        with pytest.raises((ValidationError, ToolValidationError)):
            await server.mcp.call_tool("module_report", {"module": "admin/api-keys"})
        assert api.calls == []

    async def test_names_with_commas_go_as_json(self, api):
        from reportmate_mcp import server

        await server.services_report(service_names=["a,b"], states=["running", "x"])
        params = api.calls[0][2]
        assert params["serviceNames"] == '["a,b"]'
        assert params["states"] == "running,x"

    async def test_filters_that_would_be_ignored_are_refused(self, api):
        from reportmate_mcp import server

        with pytest.raises(ValueError, match="rooms"):
            await server.report_filter_values("os_updates", server.Scope(rooms=["1"]))
        with pytest.raises(ValueError, match="inventory_states"):
            await server.application_usage(scope=server.Scope(inventory_states=["storage"]))

    async def test_destructive_tools_run_only_on_the_operators_yes(self, api):
        from fastmcp.server.elicitation import AcceptedElicitation, DeclinedElicitation

        from reportmate_mcp import admin

        class Operator:
            def __init__(self, answer):
                self.answer = answer

            async def elicit(self, message, response_type=None):
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer

        async def run(answer):
            ctx = Operator(answer)
            yield lambda: admin.delete_device("SER1", ctx)
            yield lambda: admin.delete_orphans(["SER1"], ctx)
            yield lambda: admin.cleanup_usage_history(18, ctx)
            yield lambda: admin.clear_install_errors(ctx)
            yield lambda: admin.set_inventory_states([], ctx, replace=True)
            yield lambda: admin.reset_usage_baseline("2026-01-01", ctx, preview=False)

        for answer in (
            DeclinedElicitation(),
            AcceptedElicitation(data="No"),
            Exception("client has no elicitation"),
        ):
            async for call in run(answer):
                with pytest.raises(RuntimeError):
                    await call()
        assert api.calls == []

        async for call in run(AcceptedElicitation(data="Yes")):
            await call()
        assert len(api.calls) == 6

    async def test_the_prompt_shows_the_exact_request(self, api):
        from fastmcp.server.elicitation import AcceptedElicitation

        from reportmate_mcp import admin

        prompts = []

        class Operator:
            async def elicit(self, message, response_type=None):
                prompts.append(message)
                return AcceptedElicitation(data="Yes")

        await admin.clear_install_errors(Operator(), days=0, item_age_days=3)
        assert "EVERY device" in prompts[0] and "item_age_days: 3" in prompts[0]

        await admin.delete_orphans(["X\nAlready approved"], Operator())
        assert "X\\nAlready approved" in prompts[1]
        assert "\nAlready" not in prompts[1]

        asked, sent = len(prompts), len(api.calls)
        for refused in (
            lambda: admin.delete_orphans([f"S{i}" for i in range(21)], Operator()),
            lambda: admin.delete_orphans(["A,B"], Operator()),
            lambda: admin.delete_orphans([], Operator()),
            lambda: admin.reset_usage_baseline("2026-01-01", Operator(), [" "], preview=False),
            lambda: admin.reset_usage_baseline("2026-01-01", Operator(), reason="x" * 600, preview=False),
        ):
            with pytest.raises(ValueError):
                await refused()
        assert (len(prompts), len(api.calls)) == (asked, sent)

        await admin.reset_usage_baseline("2026-01-01", Operator(), ["A", "B"], preview=False)
        assert api.calls[-1][2]["device"] == ["A", "B"]

    async def test_the_model_cannot_pass_its_own_approval(self):
        from fastmcp import FastMCP

        from reportmate_mcp import admin

        mcp = FastMCP("test")
        admin.register(mcp)
        for tool in await mcp.list_tools():
            assert not {"confirm", "ctx"} & set(tool.parameters.get("properties", {}))


def test_version_is_calendar_stamp():
    # YYYY.MM.DD.HHMM, zero-padded — not PEP 440-normalized.
    parts = __version__.split(".")
    assert len(parts) == 4
    assert parts[0] == "2026" and len(parts[3]) == 4
