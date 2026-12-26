# reportmate-mcp

A [Model Context Protocol](https://modelcontextprotocol.io) server for [ReportMate](https://reportmate.app). It exposes your device fleet to AI agents (Claude and others) as curated, read-only tools — so you can ask your fleet questions in natural language: *"which Macs are missing FileVault?"*, *"what changed on device C00EXAMPLE001?"*, *"show stale check-ins."*

Built on [FastMCP](https://github.com/jlowin/fastmcp). It is a thin layer over the ReportMate REST API (`/api/v1/*`) — the same language as the API, so request/response models can be shared over time.

## Tools

Read-only and shaped around questions rather than one per endpoint. Every report takes a `scope` (platform, inventory facets, archived devices) and is paged.

Devices:

- `search_devices` — list or filter the fleet
- `get_device_info`, `get_device`, `get_device_module` — summary, full record, or one module of a device
- `get_device_events`, `get_device_log`, `get_device_app_usage` — one device's events, tool logs and application usage

Fleet:

- `fleet_summary`, `dashboard_insights`, `top_applications` — dashboard rollup and cards
- `module_report` — every device's data for one of the ten modules
- `inventory_states`, `org_settings`

Reports:

- `services_report`, `os_updates_report`, `background_items_report`, `binaries_report`, `extensions_report`
- `vulnerabilities_report`, `detections_report`, `certificates_report`
- `identity_posture_report`, `profiles_report`
- `management_errors`, `management_error_devices`, `search_management_logs`
- `report_filter_values` — the values each report can be filtered by

Applications:

- `installed_applications`, `application_distribution`, `application_collection_health`
- `application_usage`, `application_usage_by_device`, `application_usage_for_day`

Events and health:

- `recent_events`, `get_event_payload`, `rejected_checkins`, `api_health`

### Admin tools

Off by default. `REPORTMATE_MCP_ADMIN=1` adds them, and they need an admin-scoped credential:

- `archive_device`, `unarchive_device`, `delete_device`, `set_inventory_states`
- `list_orphans`, `delete_orphans`, `database_diagnostics`, `list_api_keys`
- `usage_date_anomalies`, `usage_integrity`, `export_usage_history`, `reset_usage_baseline`, `cleanup_usage_history`
- `clear_install_errors`, `reclassify_installs`, `reclassify_certificates`

Tools that delete or replace data ask you first through the client (MCP elicitation) and refuse when the client cannot ask; the agent has no argument that approves them. Device names, log lines and event messages come from the devices, so an agent reading them can be fed text meant to steer it: leave the admin tools off for unattended agents, and keep per-call approval on in the client.

API keys cannot be created or revoked here, because a new key would be written into the conversation. Use the CLI.

## Configure

A scoped API key is the preferred credential. An OIDC bearer token or the shared client passphrase also work:

```
export REPORTMATE_API_URL=https://api.reportmate.app
export REPORTMATE_API_KEY=rm_yourclient_yoursecret
```

```
export REPORTMATE_TOKEN=eyJhbGciOi...
```

```
export REPORTMATE_PASSPHRASE=your-passphrase
```

A read-scoped key is the right fit unless the admin tools are on. `application_usage_for_day` needs a key with the `usage_aggregate` scope.

## Run

```
uv run reportmate-mcp
```

Or via container. The server talks over stdio, so `-i` is required; without it the input is closed and the server exits at once:

```
docker run -i --rm -e REPORTMATE_API_URL -e REPORTMATE_API_KEY ghcr.io/reportmate/reportmate-mcp
```

Register it with an MCP client (e.g. Claude Desktop) by pointing the client at the `reportmate-mcp` command with the environment variables set.

Development guide: [docs/development.md](docs/development.md)

## Documentation

The [wiki](https://github.com/reportmate/reportmate-mcp/wiki) is published from the [`wiki/`](wiki) folder. Change a page there by pull request; edits made directly on the wiki are overwritten.

## License

AGPL-3.0-or-later. A commercial license is available — see [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md).
