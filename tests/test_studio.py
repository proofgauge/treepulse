"""Tests for the local Treepulse Studio HTTP server."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from treepulse.studio import create_studio_server


def test_studio_endpoints() -> None:
    server = create_studio_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # GET /
        with urllib.request.urlopen(f"{base}/") as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "treepulse studio" in html

        # GET /api/meta
        with urllib.request.urlopen(f"{base}/api/meta") as resp:
            meta = json.loads(resp.read().decode("utf-8"))
            assert len(meta["themes"]) >= 4
            assert "sp500_sectors" in meta["samples"]

        # GET /api/sample
        with urllib.request.urlopen(f"{base}/api/sample?name=world_gdp") as resp:
            sample_json = resp.read().decode("utf-8")
            assert "United States" in sample_json

        # POST /api/preview
        req = urllib.request.Request(
            f"{base}/api/preview",
            data=json.dumps(
                {
                    "data": sample_json,
                    "chart": "sunburst",
                    "theme": "editorial-pastel",
                    "progress": 1.0,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "image/png"
            png_bytes = resp.read()
            assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

        # POST /api/export (png)
        req_exp = urllib.request.Request(
            f"{base}/api/export",
            data=json.dumps(
                {
                    "data": sample_json,
                    "chart": "treemap",
                    "theme": "archival-atlas",
                    "format": "png",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_exp) as resp:
            assert resp.status == 200
            assert resp.read()[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
