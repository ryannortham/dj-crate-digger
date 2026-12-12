import gzip

from fastapi import FastAPI
from fastapi.testclient import TestClient

from crate_digger.interfaces.api.assets import LibraryCompression, WebAssets


def test_public_asset_negotiation_preserves_bytes_validators_and_ranges(tmp_path):
    path = tmp_path / "entry-abc12345.js"
    source = b"export default 123;\n" * 100
    path.write_bytes(source)
    path.with_suffix(".js.gz").write_bytes(gzip.compress(source, mtime=0))
    client = TestClient(WebAssets(directory=tmp_path))
    identity = client.get("/" + path.name, headers={"Accept-Encoding": "gzip;q=0, *;q=1"})
    assert identity.content == source and "content-encoding" not in identity.headers
    encoded = client.get("/" + path.name, headers={"Accept-Encoding": "br, gzip"})
    assert encoded.content == source and encoded.headers["content-encoding"] == "gzip"
    assert encoded.headers["content-type"].startswith("text/javascript")
    assert "immutable" in encoded.headers["cache-control"]
    assert encoded.headers["vary"] == identity.headers["vary"] == "Accept-Encoding"
    assert encoded.headers["etag"] != identity.headers["etag"]
    same = client.get("/" + path.name, headers={"If-None-Match": encoded.headers["etag"]})
    assert same.status_code == 304
    part = client.get("/" + path.name, headers={"Range": "bytes=0-5", "Accept-Encoding": "gzip"})
    assert part.status_code == 206 and part.content == source[:6]
    assert "content-encoding" not in part.headers


def test_library_json_compression_respects_negotiation_and_route():
    app = FastAPI()
    app.add_middleware(LibraryCompression)

    @app.get("/api/queue")
    @app.get("/api/auth/state")
    def page():
        return {"rows": ["a" * 200] * 100}

    client = TestClient(app)
    compressed = client.get("/api/queue", headers={"Accept-Encoding": "gzip"})
    plain = client.get("/api/queue", headers={"Accept-Encoding": "gzip;q=0"})
    auth = client.get("/api/auth/state", headers={"Accept-Encoding": "gzip"})
    assert compressed.content == plain.content == auth.content
    assert compressed.headers["content-encoding"] == "gzip"
    assert int(compressed.headers["content-length"]) < len(plain.content) / 10
    assert "content-encoding" not in plain.headers and "content-encoding" not in auth.headers
