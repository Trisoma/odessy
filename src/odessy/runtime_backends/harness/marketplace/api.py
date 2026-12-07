"""Authenticated loopback routes for native DSH marketplace operations."""
from __future__ import annotations

import asyncio


def register(app):
    from fastapi import HTTPException
    from pydantic import BaseModel, ConfigDict, Field
    from odessy.runtime_backends.harness.marketplace import Marketplace, MarketplaceError

    class Mutation(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        name: str = Field(max_length=214)
        version: str = Field(default="", max_length=80)
        action: str

    market = Marketplace()

    async def invoke(function, *args):
        try:
            return await asyncio.to_thread(function, *args)
        except MarketplaceError as exc:
            raise HTTPException(400, str(exc)) from None
        except Exception:
            raise HTTPException(503, "Plugin operation unavailable. The active bundle list was not changed.") from None

    @app.get('/v1/plugins/catalog')
    async def catalog(q: str = ""):
        return await invoke(market.catalog, q)

    @app.get('/v1/plugins/details')
    async def details(name: str, version: str = "latest"):
        return await invoke(market.details, name, version)

    @app.get('/v1/plugins')
    async def inventory():
        return await invoke(market.inventory)

    # Resolve the local Pydantic class without postponed-annotation lookup.
    async def mutate(request):
        if request.action == "install":
            return await invoke(market.install, request.name, request.version)
        if request.action in ("enable", "disable"):
            return await invoke(market.set_enabled, request.name, request.action == "enable")
        raise HTTPException(400, "Unknown plugin operation")
    mutate.__annotations__["request"] = Mutation
    app.post('/v1/plugins')(mutate)
