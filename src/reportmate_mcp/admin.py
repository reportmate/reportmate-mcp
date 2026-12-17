"""Admin tools: lifecycle and maintenance, off unless REPORTMATE_MCP_ADMIN is set.

They need an admin-scoped credential. Every tool that deletes or replaces data
refuses to run without ``confirm=True``, so a call made on the strength of text
read from a device stops at a refusal the operator can see.
"""

from __future__ import annotations

from typing import Any, Literal

from fastmcp import FastMCP
from pydantic import BaseModel

from . import server

READ = {"readOnlyHint": True, "openWorldHint": False}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
DESTRUCTIVE = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}


class InventoryState(BaseModel):
    serialNumber: str
    state: Literal["checked_out", "storage", "decommissioning"]
    storageLocation: str | None = None
    leaseNumber: str | None = None
    assetTag: str | None = None


async def send(method: str, path: str, body: Any = None, **params: Any) -> Any:
    return await server.client().request(
        method, f"/api/v1{path}", params=server.query(**params), json=body
    )


def require(confirm: bool, action: str) -> None:
    if not confirm:
        raise ValueError(f"refusing to {action} without confirm=True; ask the operator first")


async def archive_device(serial_number: str) -> Any:
    """Archive a device: hidden from reports, data kept."""
    return await send("PATCH", f"/device/{server.segment(serial_number)}/archive")


async def unarchive_device(serial_number: str) -> Any:
    """Return an archived device to reports."""
    return await send("PATCH", f"/device/{server.segment(serial_number)}/unarchive")


async def delete_device(serial_number: str, confirm: bool = False) -> Any:
    """Permanently delete a device and all of its data."""
    require(confirm, f"delete {serial_number}")
    return await send("DELETE", f"/device/{server.segment(serial_number)}", confirm=True)


async def set_inventory_states(
    devices: list[InventoryState], replace: bool = False, confirm: bool = False
) -> Any:
    """Write inventory states in bulk. replace clears every device not listed."""
    if replace:
        require(confirm, "replace every device's inventory state")
    body = {
        "devices": [d.model_dump(exclude_none=True) for d in devices],
        "replace": replace,
    }
    return await send("PUT", "/inventory-state", body)


async def list_api_keys() -> Any:
    """API key clients and scopes. Key values are never returned."""
    return await server.read("/admin/api-keys")


async def database_diagnostics() -> Any:
    """Duplicates, orphans, retention and bloat."""
    return await server.read("/debug/database")


async def list_orphans(samples: int = 5) -> Any:
    """Count module rows whose device no longer exists, with sample ids."""
    return await server.read("/admin/orphans", samples=samples)


async def delete_orphans(device_ids: list[str], confirm: bool = False) -> Any:
    """Permanently delete the rows of the named orphaned device ids."""
    require(confirm, f"delete rows of {len(device_ids)} device ids")
    return await send("DELETE", "/admin/orphans", device_ids=device_ids, confirm=True)


async def usage_date_anomalies(floor: str = "", limit: int = 100) -> Any:
    """Usage rows dated in the future or before floor (YYYY-MM-DD)."""
    return await server.read("/admin/usage-history/date-anomalies", floor=floor, limit=limit)


async def usage_integrity(days: int = 7, sample: int = 20) -> Any:
    """Check stored usage totals for impossible values."""
    return await server.read("/admin/usage-history/integrity", days=days, sample=sample)


async def export_usage_history(from_date: str, to_date: str) -> str:
    """Usage history between two dates (YYYY-MM-DD) as CSV. Large: keep it short."""
    return await server.client().get_text(
        "/api/v1/admin/usage-history/export", params={"from": from_date, "to": to_date}
    )


async def reset_usage_baseline(
    before: str, serial_numbers: list[str] = [], reason: str = "", confirm: bool = False
) -> Any:
    """Remove usage history before a date, for the named devices or the whole
    fleet. Without confirm the API returns a preview and changes nothing."""
    params = server.query(before=before, reason=reason, confirm=confirm)
    if serial_numbers:
        params["device"] = serial_numbers
    return await server.client().request(
        "POST", "/api/v1/admin/usage-history/reset-baseline", params=params
    )


async def cleanup_usage_history(months: int, confirm: bool = False) -> Any:
    """Permanently delete usage history older than the given months."""
    require(confirm, f"delete usage history older than {months} months")
    return await send("DELETE", "/admin/usage-history/cleanup", months=months)


async def clear_install_errors(
    days: int = 10, item_age_days: float | None = None, confirm: bool = False
) -> Any:
    """Clear stored install errors from devices that have not reported for the
    given days; 0 clears every device until its next check-in."""
    require(confirm, "clear stored install errors")
    return await send(
        "DELETE", "/admin/installs/clear-errors", days=days, item_age_days=item_age_days
    )


async def reclassify_installs(batch: int = 200, limit: int | None = None) -> Any:
    """Re-run the install status classifier over stored rows."""
    return await send("POST", "/admin/installs/reclassify", batch=batch, limit=limit)


async def reclassify_certificates(batch: int = 100, limit: int | None = None) -> Any:
    """Re-run the certificate classifier over stored rows."""
    return await send(
        "POST", "/admin/security/certificates/reclassify", batch=batch, limit=limit
    )


TOOLS = (
    (archive_device, WRITE),
    (unarchive_device, WRITE),
    (delete_device, DESTRUCTIVE),
    (set_inventory_states, DESTRUCTIVE),
    (list_api_keys, READ),
    (database_diagnostics, READ),
    (list_orphans, READ),
    (delete_orphans, DESTRUCTIVE),
    (usage_date_anomalies, READ),
    (usage_integrity, READ),
    (export_usage_history, READ),
    (reset_usage_baseline, DESTRUCTIVE),
    (cleanup_usage_history, DESTRUCTIVE),
    (clear_install_errors, DESTRUCTIVE),
    (reclassify_installs, WRITE),
    (reclassify_certificates, WRITE),
)


def register(mcp: FastMCP) -> None:
    for fn, hints in TOOLS:
        mcp.tool(fn, annotations=hints)
