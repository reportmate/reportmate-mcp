"""Admin tools: lifecycle and maintenance, off unless REPORTMATE_MCP_ADMIN is set.

They need an admin-scoped credential. Every tool that deletes or replaces data
asks the operator through the client (MCP elicitation) and runs only on their
answer. An argument would not do: the model fills in arguments, and it may be
acting on text a device put in front of it.
"""

from __future__ import annotations

from typing import Any, Literal

from fastmcp import Context, FastMCP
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


async def approve(ctx: Context, action: str) -> None:
    """Return only if the person at the client agrees to the action."""
    try:
        answer = await ctx.elicit(f"Allow ReportMate to {action}?", ["No", "Yes"])
    except Exception as error:
        raise RuntimeError(
            f"cannot {action}: this client could not ask the operator for approval. "
            "Use the ReportMate CLI instead."
        ) from error
    if answer.action != "accept" or answer.data != "Yes":
        raise RuntimeError(f"the operator did not approve: {action}")


async def archive_device(serial_number: str) -> Any:
    """Archive a device: hidden from reports, data kept."""
    return await send("PATCH", f"/device/{server.segment(serial_number)}/archive")


async def unarchive_device(serial_number: str) -> Any:
    """Return an archived device to reports."""
    return await send("PATCH", f"/device/{server.segment(serial_number)}/unarchive")


async def delete_device(serial_number: str, ctx: Context) -> Any:
    """Permanently delete a device and all of its data."""
    await approve(ctx, f"permanently delete device {serial_number} and its data")
    return await send("DELETE", f"/device/{server.segment(serial_number)}", confirm=True)


async def set_inventory_states(
    devices: list[InventoryState], ctx: Context, replace: bool = False
) -> Any:
    """Write inventory states in bulk. replace clears every device not listed."""
    if replace:
        await approve(
            ctx,
            f"set {len(devices)} inventory states and clear every other device's state",
        )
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


async def delete_orphans(device_ids: list[str], ctx: Context) -> Any:
    """Permanently delete the rows of the named orphaned device ids."""
    ids = ", ".join(device_ids)
    await approve(ctx, f"permanently delete the rows of {ids}")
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
    before: str,
    ctx: Context,
    serial_numbers: list[str] = [],
    reason: str = "",
    preview: bool = True,
) -> Any:
    """Remove usage history before a date, for the named devices or the whole
    fleet. Returns a preview and changes nothing unless preview is False."""
    if not preview:
        who = ", ".join(serial_numbers) or "the whole fleet"
        await approve(ctx, f"remove usage history before {before} for {who}")
    params = server.query(before=before, reason=reason, confirm=not preview)
    if serial_numbers:
        params["device"] = serial_numbers
    return await server.client().request(
        "POST", "/api/v1/admin/usage-history/reset-baseline", params=params
    )


async def cleanup_usage_history(months: int, ctx: Context) -> Any:
    """Permanently delete usage history older than the given months."""
    await approve(ctx, f"permanently delete usage history older than {months} months")
    return await send("DELETE", "/admin/usage-history/cleanup", months=months)


async def clear_install_errors(
    ctx: Context, days: int = 10, item_age_days: float | None = None
) -> Any:
    """Clear stored install errors from devices that have not reported for the
    given days; 0 clears every device until its next check-in."""
    await approve(ctx, f"clear install errors from devices silent for {days} days")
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
