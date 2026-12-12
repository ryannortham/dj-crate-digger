"""HTTP compression for static assets and paged library responses."""

import re
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send


def _accepts_gzip(value: str) -> bool:
    wildcard = False
    for coding in value.lower().split(","):
        name, _, parameter = coding.strip().partition(";")
        quality = parameter.strip().removeprefix("q=")
        try:
            accepted = not parameter or 0 < float(quality) <= 1
        except ValueError:
            accepted = False
        if name.strip() == "gzip":
            return accepted
        if name.strip() == "*":
            wildcard = accepted
    return wildcard


class WebAssets(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        headers = Headers(scope=scope)
        suffix = Path(path).suffix
        compressible = suffix in {".css", ".js"}
        response = None
        if (
            compressible
            and "range" not in headers
            and _accepts_gzip(headers.get("accept-encoding", ""))
        ):
            try:
                response = await super().get_response(path + ".gz", scope)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
            else:
                response.headers["Content-Encoding"] = "gzip"
                response.headers["Content-Type"] = (
                    "text/javascript" if suffix == ".js" else "text/css"
                )
        if response is None:
            response = await super().get_response(path, scope)
        if compressible:
            response.headers.add_vary_header("Accept-Encoding")
        if re.search(r"-[\w-]{8}\.\w+$", path):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


class LibraryCompression:
    """Compress large JSON reads without buffering audio, event streams or credentials."""

    routes = re.compile(
        r"/api/(?:queue|people(?:/\d+)?|tracks/(?:reviewed|history|\d+)|digs|runs(?:/\d+)?)"
    )

    def __init__(self, app: ASGIApp):
        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=4096, compresslevel=1)

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if (
            scope["type"] == "http"
            and scope["method"] == "GET"
            and self.routes.fullmatch(scope["path"])
            and _accepts_gzip(Headers(scope=scope).get("accept-encoding", ""))
        ):
            await self.compressed(scope, receive, send)
        else:
            await self.app(scope, receive, send)
