"""Collection-host routes. Auth integration supplies an owner-session dependency.

Only POST /api/collection-hosts/register bypasses normal API authentication; it
authenticates its own short-lived enrolment bearer. All other routes require owner_gate.
"""

from __future__ import annotations

import inspect

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from crate_digger.app.collection_host_migration import migrate, rollback


class PairBody(BaseModel):
    origin: str


class RegisterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempt_id: str
    host_id: str
    certificate_pem: str = Field(max_length=16384)
    credential: str = Field(max_length=1024)
    label: str = Field(max_length=200)


class TestBody(BaseModel):
    address: str


class SaveBody(TestBody):
    collections: list[str] = Field(max_length=1000)


class MigrateBody(BaseModel):
    local: str
    collection_id: str
    dry_run: bool = True


class EnableBody(BaseModel):
    enabled: bool
    confirmed: bool = False


async def owner_session(request: Request):
    """Fail closed until the owner-auth module installs its gate on app.state."""
    gate = getattr(request.app.state, "owner_session_gate", None)
    if gate is None:
        raise HTTPException(403, "Owner login is required to manage collection hosts")
    result = gate(request)
    if inspect.isawaitable(result):
        await result


def pairing_material(services, origin: str) -> dict:
    if origin.rstrip("/") != services.config.api.public_origin:
        raise HTTPException(400, "Use the configured public HTTPS origin for pairing")
    return services.collection_hosts.pairing(origin)


def register(app, services, owner_gate=owner_session) -> None:
    hosts = services.collection_hosts
    router = APIRouter(prefix="/api/collection-hosts", dependencies=[Depends(owner_gate)])

    @app.post("/api/collection-hosts/register")
    def enrol(body: RegisterBody, request: Request):
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            raise HTTPException(401, "Enrolment bearer required")
        try:
            return hosts.register(auth[7:], body.model_dump())
        except (ValueError, KeyError) as error:
            raise HTTPException(401, "Invalid, expired or already used pairing file") from error

    @router.get("")
    def listing():
        return hosts.list()

    @router.get("/installers/{platform}")
    def installer(platform: str):
        path = services.config.collection_hosts.installers.get(platform)
        if platform not in {"macos", "windows"} or path is None or not path.is_file():
            raise HTTPException(404, "This native installer is not included in this release")
        return FileResponse(path, filename=path.name)

    @router.post("/pairing")
    def pairing(body: PairBody):
        return JSONResponse(
            pairing_material(services, body.origin),
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'attachment; filename="crate-digger-pairing.json"',
            },
        )

    @router.post("/{connection}/test")
    def test(connection: str, body: TestBody):
        return hosts.test(connection, body.address)

    @router.post("/{connection}/save")
    def save(connection: str, body: SaveBody):
        return hosts.save(connection, body.address, body.collections)

    @router.post("/{connection}/disconnect")
    def disconnect(connection: str):
        return hosts.disconnect(connection)

    @router.post("/{connection}/revocation-address")
    def revocation_address(connection: str, body: TestBody):
        return hosts.revocation_address(connection, body.address)

    @router.post("/{connection}/migrate")
    def migration(connection: str, body: MigrateBody):
        return migrate(hosts, body.local, connection, body.collection_id, body.dry_run)

    @router.post("/instances/{instance}/rollback")
    def undo(instance: str):
        return rollback(hosts, instance)

    @router.patch("/instances/{instance}")
    def enable(instance: str, body: EnableBody):
        return hosts.set_enabled(instance, body.enabled, body.confirmed)

    app.include_router(router)
