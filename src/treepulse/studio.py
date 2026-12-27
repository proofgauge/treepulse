"""Local dark-mode Web Studio UI for treepulse."""

from __future__ import annotations

import io
import json
import tempfile
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .export import export_animation
from .io import get_sample_dataset, list_sample_datasets, parse_csv, parse_json
from .models import RenderConfig, TimeSeries
from .render import render_frame
from .themes import list_themes


def _timeseries_to_json(ts: TimeSeries) -> str:
    payload: dict[str, Any] = {
        "title": ts.title,
        "subtitle": ts.subtitle,
        "prefix": ts.prefix,
        "suffix": ts.suffix,
        "unit": ts.unit,
        "source": ts.source,
        "snapshots": [
            {
                "period": snap.period,
                "note": snap.note,
                "groups": [
                    {
                        "name": g.name,
                        "color": g.color,
                        "items": [
                            {
                                k: v
                                for k, v in asdict(it).items()
                                if v is not None and k != "category"
                            }
                            for it in g.items
                        ],
                    }
                    for g in snap.groups
                ],
            }
            for snap in ts.snapshots
        ],
    }
    return json.dumps(payload, indent=2)


def _parse_user_data(raw_text: str, fmt: str = "auto") -> TimeSeries:
    stripped = raw_text.removeprefix("\ufeff").strip()
    if fmt == "csv" or (fmt == "auto" and not stripped.startswith("{")):
        return parse_csv(stripped)
    return parse_json(stripped)


STUDIO_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>treepulse studio</title>
  <style>
:root { color-scheme: dark; }
    :root {
      --bg: #0b0f17;
      --panel: #111827;
      --panel-2: #161f30;
      --border: #243044;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #22c55e;
      --accent-2: #06b6d4;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      display: grid;
      grid-template-rows: 56px 1fr;
      height: 100vh;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 20px;
      background: var(--panel);
      border-bottom: 1px solid var(--border);
    }
    header .brand {
      font-weight: 700;
      font-size: 16px;
      letter-spacing: 0.03em;
      display: flex;
      align-items: center;
      gap: 10px;
    }
    header .badge {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(34, 197, 94, 0.14);
      color: var(--accent);
      border: 1px solid rgba(34, 197, 94, 0.35);
    }
    main {
      display: grid;
      grid-template-columns: 400px 1fr;
      min-height: 0;
    }
    aside {
      background: var(--panel);
      border-right: 1px solid var(--border);
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
      overflow-y: auto;
    }
    label {
      display: block;
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
      margin-bottom: 5px;
    }
    select, input[type="range"], textarea, button {
      font-family: inherit;
    }
    select, textarea {
      width: 100%;
      background: var(--panel-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 10px;
      font-size: 13px;
    }
    textarea {
      flex: 1;
      min-height: 220px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      line-height: 1.45;
      resize: vertical;
    }
    .row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .btn-row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    button {
      background: var(--panel-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 12px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s, border-color 0.15s;
    }
    button:hover { border-color: var(--accent-2); }
    button.primary {
      background: var(--accent);
      color: #052e16;
      border-color: var(--accent);
    }
    section.stage {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px;
      gap: 14px;
      overflow: auto;
    }
    .preview-box {
      width: 100%;
      max-width: 1060px;
      aspect-ratio: 16 / 9;
      background: #060910;
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .preview-box img {
      width: 100%;
      height: 100%;
      object-fit: contain;
      display: block;
    }
    .status {
      font-size: 12px;
      color: var(--muted);
      min-height: 18px;
    }
    .status.error { color: #f87171; }

    /* Keep both work areas reachable when a second column no longer fits. */
    .studio-nav { display: none; }
    #studio-editor, #studio-preview { min-width: 0; }
    #status { max-width: 100%; overflow-wrap: anywhere; }
    :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    @media (max-width: 800px) {
      html { scroll-padding-top: 52px; }
      body { display: block; height: auto; overflow: visible; }
      .studio-nav {
        display: flex;
        position: sticky;
        top: 0;
        z-index: 2;
        background: var(--bg);
        border-bottom: 1px solid var(--border);
      }
      .studio-nav a {
        flex: 1;
        color: var(--accent);
        text-align: center;
        padding: 13px 4px;
        font-size: 15px;
        font-weight: 600;
        text-underline-offset: 3px;
      }
      .studio-nav a:focus-visible { outline-offset: -3px; }
      aside { border-right: 0; padding: 14px; overflow: visible; }
      .row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .row > *, select, input, textarea { min-width: 0; max-width: 100%; }
      button, select, input:not([type="checkbox"]) { min-height: 44px; }
      select, textarea, input[type="text"], input[type="number"] { font-size: 16px; }
      button { white-space: normal; overflow-wrap: anywhere; }
      header { flex-wrap: wrap; gap: 12px; padding: 12px 16px; }
      header .btn-row {
        display: grid;
        width: 100%;
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }
      main { display: block; }
      section.stage { padding: 14px; overflow: visible; }
      #editor { min-height: 240px; }
    }
    @media (max-width: 420px) {
      .row { grid-template-columns: minmax(0, 1fr); }
    }
  </style>
</head>
<body>
  <nav class="studio-nav" aria-label="Studio sections">
    <a href="#studio-editor">Settings</a>
    <a href="#studio-preview">Preview</a>
  </nav>
  <header>
    <div class="brand">
      <span>treepulse studio</span>
      <span class="badge">v1.0.0</span>
    </div>
    <div class="btn-row">
      <button onclick="exportMedia('png')">Export PNG</button>
      <button onclick="exportMedia('gif')">Export GIF</button>
      <button onclick="exportMedia('mp4')">Export MP4</button>
      <button onclick="exportMedia('webm')">Export Alpha WebM</button>
    </div>
  </header>
  <main>
    <aside id="studio-editor" tabindex="-1" aria-label="Settings">
      <div class="row">
        <div>
          <label for="sample">Sample Preset</label>
          <select id="sample" onchange="loadSample()"></select>
        </div>
        <div>
          <label for="chart">Chart Mode</label>
          <select id="chart" onchange="refreshPreview()">
            <option value="treemap">Treemap</option>
            <option value="sunburst">Sunburst</option>
          </select>
        </div>
      </div>
      <div class="row">
        <div>
          <label for="theme">Theme</label>
          <select id="theme" onchange="refreshPreview()"></select>
        </div>
        <div>
          <label for="progress">Timeline (<span id="progVal">100%</span>)</label>
          <input id="progress" type="range" min="0" max="100" value="100"
                 oninput="document.getElementById('progVal').textContent=this.value+'%'"
                 onchange="refreshPreview()" style="width:100%;margin-top:8px;" />
        </div>
      </div>
      <div style="display:flex;flex-direction:column;flex:1;min-height:0;">
        <label for="editor">Hierarchy Data (JSON or CSV)</label>
        <textarea id="editor" spellcheck="false"></textarea>
      </div>
      <button class="primary" onclick="refreshPreview()">Render Live Preview</button>
    </aside>
    <section class="stage" id="studio-preview" tabindex="-1" aria-label="Preview">
      <div class="preview-box">
        <img id="preview" alt="Treepulse Live Preview" />
      </div>
      <div id="status" role="status" class="status">Ready.</div>
    </section>
  </main>
  <script>
    async function init() {
      const res = await fetch('/api/meta');
      const meta = await res.json();
      const sSel = document.getElementById('sample');
      meta.samples.forEach(function(name) {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = name;
        sSel.appendChild(opt);
      });
      const tSel = document.getElementById('theme');
      meta.themes.forEach(function(t) {
        const opt = document.createElement('option');
        opt.value = t.name;
        opt.textContent = t.display_name;
        tSel.appendChild(opt);
      });
      await loadSample();
    }
    async function loadSample() {
      const name = document.getElementById('sample').value;
      const res = await fetch('/api/sample?name=' + encodeURIComponent(name));
      document.getElementById('editor').value = await res.text();
      await refreshPreview();
    }
    function setStatus(msg, isErr) {
      const el = document.getElementById('status');
      el.textContent = msg;
      el.className = isErr ? 'status error' : 'status';
    }
    async function refreshPreview() {
      setStatus('Rendering preview...', false);
      const body = {
        data: document.getElementById('editor').value,
        chart: document.getElementById('chart').value,
        theme: document.getElementById('theme').value,
        progress: Number(document.getElementById('progress').value) / 100.0
      };
      const res = await fetch('/api/preview', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
      });
      if (!res.ok) {
        setStatus('Error: ' + (await res.text()), true);
        return;
      }
      const blob = await res.blob();
      document.getElementById('preview').src = URL.createObjectURL(blob);
      setStatus('Preview updated.', false);
    }
    async function exportMedia(ext) {
      setStatus('Exporting .' + ext + ' ...', false);
      const body = {
        data: document.getElementById('editor').value,
        chart: document.getElementById('chart').value,
        theme: document.getElementById('theme').value,
        progress: Number(document.getElementById('progress').value) / 100.0,
        format: ext,
        transparent: ext === 'webm'
      };
      const res = await fetch('/api/export', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
      });
      if (!res.ok) {
        setStatus('Export failed: ' + (await res.text()), true);
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'treepulse-export.' + ext;
      a.click();
      setStatus('Exported treepulse-export.' + ext, false);
    }
    init();
  </script>
</body>
</html>
"""


class StudioHandler(BaseHTTPRequestHandler):
    """HTTP request handler for Treepulse Studio."""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_bytes(self, data: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            self._send_bytes(STUDIO_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if self.path == "/api/meta":
            payload = {
                "samples": list_sample_datasets(),
                "themes": [
                    {"name": t.name, "display_name": t.display_name, "description": t.description}
                    for t in list_themes()
                ],
            }
            self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json")
            return
        if self.path.startswith("/api/sample"):
            name = "sp500_sectors"
            if "name=" in self.path:
                name = self.path.split("name=", 1)[1].split("&", 1)[0]
            try:
                ts = get_sample_dataset(name)
            except ValueError as exc:
                self._send_bytes(str(exc).encode("utf-8"), "text/plain", HTTPStatus.BAD_REQUEST)
                return
            self._send_bytes(_timeseries_to_json(ts).encode("utf-8"), "application/json")
            return
        self._send_bytes(b"Not Found", "text/plain", HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
            ts = _parse_user_data(str(payload.get("data", "")))
            chart = "sunburst" if payload.get("chart") == "sunburst" else "treemap"
            theme = str(payload.get("theme") or "market-heatmap")
            progress = float(payload.get("progress", 1.0))
            if not 0 <= progress <= 1:
                raise ValueError("Progress must be between 0 and 1.")
        except Exception as exc:
            self._send_bytes(str(exc).encode("utf-8"), "text/plain", HTTPStatus.BAD_REQUEST)
            return

        if self.path == "/api/preview":
            cfg = RenderConfig(
                chart=chart,
                theme=theme,
                width=960,
                height=540,
                supersample=2,
            )
            img = render_frame(ts, cfg, progress=progress, entrance=1.0)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            self._send_bytes(buf.getvalue(), "image/png")
            return

        if self.path == "/api/export":
            ext = str(payload.get("format") or "png").lower().lstrip(".")
            if ext not in ("png", "gif", "mp4", "webm"):
                self._send_bytes(b"Unsupported format", "text/plain", HTTPStatus.BAD_REQUEST)
                return
            transparent = bool(payload.get("transparent", ext == "webm"))
            cfg = RenderConfig(
                chart=chart,
                theme=theme,
                width=960 if ext == "gif" else 1280,
                height=540 if ext == "gif" else 720,
                fps=18 if ext == "gif" else 24,
                duration_per_step=1.2,
                hold_start=0.3,
                hold_end=0.6,
                transparent=transparent,
            )
            mime_map = {
                "png": "image/png",
                "gif": "image/gif",
                "mp4": "video/mp4",
                "webm": "video/webm",
            }
            with tempfile.TemporaryDirectory() as tmpdir:
                out_path = Path(tmpdir) / f"export.{ext}"
                try:
                    export_animation(ts, out_path, cfg, progress=progress)
                    data = out_path.read_bytes()
                except Exception as exc:
                    self._send_bytes(
                        str(exc).encode("utf-8"), "text/plain", HTTPStatus.INTERNAL_SERVER_ERROR
                    )
                    return
            self._send_bytes(data, mime_map[ext])
            return

        self._send_bytes(b"Not Found", "text/plain", HTTPStatus.NOT_FOUND)


def create_studio_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer bound to host:port."""
    return ThreadingHTTPServer((host, port), StudioHandler)


def serve_studio(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Start the local Treepulse Studio server and block until interrupted."""
    server = create_studio_server(host, port)
    actual_port = server.server_address[1]
    print(f"treepulse studio running at http://{host}:{actual_port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
