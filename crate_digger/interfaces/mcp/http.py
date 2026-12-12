"""Own the SDK session manager for the lifespan of the mounted HTTP service."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import anyio
from starlette.types import ASGIApp, Receive, Scope, Send

from crate_digger.app.runner import Runner
from crate_digger.app.services import Services


@asynccontextmanager
async def http_transport(services: Services, runner: Runner) -> AsyncGenerator[ASGIApp, None]:
    def build():
        from crate_digger.interfaces.mcp.server import create_mcp

        server = create_mcp(services, runner)
        app = server.streamable_http_app(
            streamable_http_path="/mcp",
            stateless_http=True,
            json_response=True,
            host="0.0.0.0",  # noqa: S104 - Access is checked by the outer HTTP middleware.
        )
        return server, app

    async def run(*, task_status: anyio.abc.TaskStatus[ASGIApp]):
        server, app = await anyio.to_thread.run_sync(build)
        async with server.session_manager.run():
            task_status.started(app)
            await anyio.sleep_forever()

    # The first MCP client starts the SDK in the lifespan task group. Its session
    # manager outlives that request and shuts down in the same task that entered it.
    async with anyio.create_task_group() as tasks:
        app: ASGIApp | None = None
        lock = anyio.Lock()

        async def handle(scope: Scope, receive: Receive, send: Send):
            nonlocal app
            if app is None:
                async with lock:
                    if app is None:
                        app = await tasks.start(run)
            await app(scope, receive, send)

        try:
            yield handle
        finally:
            tasks.cancel_scope.cancel()
