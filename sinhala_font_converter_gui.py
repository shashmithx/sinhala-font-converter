#!/usr/bin/env python3
"""
sinhala_font_converter_gui.py

Standalone-ready Web UI for fix_un_sinhala_fonts.py with native macOS
Finder file/folder pickers and Old Font Status Preview.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

# Support both normal execution and PyInstaller frozen bundle
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    sys.path.insert(0, str(Path(sys._MEIPASS)))  # type: ignore[attr-defined]
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import fix_un_sinhala_fonts as converter

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Sinhala Font Converter (Legacy / UN-* → UNI-*)</title>
<style>
  :root {
    --bg: #0f172a;
    --card: #1e293b;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --accent-hover: #0ea5e9;
    --ok: #4ade80;
    --warn: #facc15;
    --err: #f87171;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 24px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
  }
  .container { max-width: 1020px; margin: 0 auto; }
  h1 { margin: 0 0 6px; font-size: 22px; }
  h2 { margin: 0 0 10px; font-size: 15px; color: var(--text); }
  .subtitle { color: var(--muted); font-size: 13px; margin-bottom: 18px; }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px;
    margin-bottom: 14px;
  }
  .row { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; }
  .row:last-child { margin-bottom: 0; }
  label { font-size: 13px; color: var(--muted); min-width: 130px; }
  input[type="text"], select {
    flex: 1;
    background: #0f172a;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 13px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px;
    margin-bottom: 12px;
  }
  .field { display: flex; flex-direction: column; gap: 5px; }
  .field label { min-width: 0; }
  .checks { display: flex; flex-wrap: wrap; gap: 16px; font-size: 13px; }
  .checks label { min-width: 0; color: var(--text); display: flex; align-items: center; gap: 6px; cursor: pointer; }
  button {
    background: #334155;
    color: var(--text);
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 8px 13px;
    font-size: 13px;
    cursor: pointer;
    font-weight: 500;
  }
  button:hover { background: #475569; }
  button.primary {
    background: var(--accent);
    color: #0f172a;
    border-color: var(--accent);
    font-weight: 600;
  }
  button.primary:hover { background: var(--accent-hover); }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  .actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  pre {
    background: #020617;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
    height: 240px;
    overflow: auto;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px;
    line-height: 1.5;
    margin: 0;
    white-space: pre-wrap;
  }
  .status { font-size: 13px; color: var(--muted); margin-left: auto; }
  .preview-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; flex-wrap: wrap; }
  .preview-list { display: flex; flex-direction: column; gap: 10px; max-height: 340px; overflow-y: auto; }
  .font-item {
    background: #0f172a;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
  }
  .font-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
  .font-name { font-weight: 600; font-size: 14px; }
  .badge {
    font-size: 11px;
    font-weight: 600;
    padding: 3px 8px;
    border-radius: 999px;
    border: 1px solid transparent;
  }
  .badge.legacy { background: rgba(56, 189, 248, 0.15); color: var(--accent); border-color: rgba(56, 189, 248, 0.35); }
  .badge.repair { background: rgba(250, 204, 21, 0.15); color: var(--warn); border-color: rgba(250, 204, 21, 0.35); }
  .badge.ok { background: rgba(74, 222, 128, 0.15); color: var(--ok); border-color: rgba(74, 222, 128, 0.35); }
  .meta { font-size: 12px; color: var(--muted); margin-bottom: 6px; }
  .issues { font-size: 12px; color: var(--warn); margin: 4px 0 8px; padding-left: 16px; }
  .sample-box {
    background: #020617;
    border: 1px solid #1e293b;
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 22px;
    line-height: 1.4;
    color: #f8fafc;
  }
  .empty-note { font-size: 13px; color: var(--muted); }
</style>
</head>
<body>
<div class="container">
  <h1>Sinhala Font Converter</h1>
  <div class="subtitle">Inspect old font status, convert legacy ASCII Sinhala fonts (FM-*, DL-*, ISI-*), and repair UN-* Unicode fonts into UNI-* OpenType fonts.</div>

  <div class="card">
    <div class="row">
      <label for="inputPath">Input (File or Folder)</label>
      <input type="text" id="inputPath" value="__DEFAULT_INPUT__" />
      <button onclick="pickPath('file', 'inputPath')">File...</button>
      <button onclick="pickPath('folder', 'inputPath')">Folder...</button>
    </div>
    <div class="row">
      <label for="outputPath">Output Folder</label>
      <input type="text" id="outputPath" value="__DEFAULT_OUTPUT__" />
      <button onclick="pickPath('folder', 'outputPath')">Browse...</button>
    </div>
  </div>

  <div class="card">
    <div class="grid">
      <div class="field">
        <label for="mode">Mode</label>
        <select id="mode">
          <option value="auto" selected>auto (detect)</option>
          <option value="legacy">legacy (FM/DL/ISI → UNI)</option>
          <option value="unicode">unicode (UN-* → UNI)</option>
        </select>
      </div>
      <div class="field">
        <label for="encoding">Legacy Encoding</label>
        <select id="encoding">
          <option value="auto" selected>auto</option>
          <option value="fm">fm (FMAbhaya / Wijesekara)</option>
          <option value="dl">dl (DL-Manel / DL-*)</option>
          <option value="isi">isi (ISI-*)</option>
        </select>
      </div>
      <div class="field">
        <label for="gdefMode">GDEF Mode</label>
        <select id="gdefMode">
          <option value="marks" selected>marks (standard)</option>
          <option value="base">base</option>
          <option value="preserve">preserve</option>
        </select>
      </div>
      <div class="field">
        <label for="prefix">Output Prefix</label>
        <input type="text" id="prefix" value="UNI-" />
      </div>
    </div>
    <div class="checks">
      <label><input type="checkbox" id="recursive" /> Recursive</label>
      <label><input type="checkbox" id="dryRun" /> Dry Run</label>
      <label><input type="checkbox" id="keepAscii" /> Keep ASCII</label>
      <label><input type="checkbox" id="forcePrefix" /> Force Prefix</label>
    </div>
  </div>

  <div class="card actions">
    <button id="previewBtn" onclick="previewOldFonts()">Preview Old Fonts</button>
    <button class="primary" id="convertBtn" onclick="runJob(false)">Convert Fonts</button>
    <button id="verifyBtn" onclick="runJob(true)">Verify Only</button>
    <button onclick="openOutput()">Open Output Folder</button>
    <button onclick="document.getElementById('log').textContent=''">Clear Log</button>
    <span class="status" id="status">Ready</span>
  </div>

  <div class="card">
    <div class="preview-header">
      <h2>Old Font Status Preview</h2>
      <div style="display:flex; gap:8px; align-items:center; flex:1; max-width:440px;">
        <label for="sampleInput" style="min-width:auto;">Sample:</label>
        <input type="text" id="sampleInput" value="රු රූ රැ රෑ ක්‍රු ක්‍රූ ප්‍රු ග්‍රු" oninput="updateSampleBoxes()" />
      </div>
    </div>
    <div id="previewList" class="preview-list">
      <div class="empty-note">Click "Preview Old Fonts" or select a font file/folder to inspect its encoding, cmap, GDEF, GSUB, and live rendering.</div>
    </div>
  </div>

  <div class="card">
    <h2>Conversion Log</h2>
    <pre id="log">Ready. Select a legacy (FM/DL/ISI) or UN-* font file/folder and click "Convert Fonts".</pre>
  </div>
</div>

<script>
let dynamicStyleEl = null;

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function pickPath(kind, targetId) {
  const res = await fetch('/api/pick?kind=' + encodeURIComponent(kind));
  const data = await res.json();
  if (data.path) {
    document.getElementById(targetId).value = data.path;
    if (targetId === 'inputPath') {
      previewOldFonts();
    }
  }
}

async function openOutput() {
  const out = document.getElementById('outputPath').value;
  await fetch('/api/open', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({path: out})
  });
}

function updateSampleBoxes() {
  const txt = document.getElementById('sampleInput').value;
  document.querySelectorAll('.sample-box[data-mode="unicode"]').forEach(el => {
    el.textContent = txt || 'රු රූ රැ රෑ';
  });
}

async function previewOldFonts() {
  const previewList = document.getElementById('previewList');
  const status = document.getElementById('status');
  const btn = document.getElementById('previewBtn');
  btn.disabled = true;
  status.textContent = 'Inspecting fonts...';
  previewList.innerHTML = '<div class="empty-note">Scanning fonts...</div>';

  try {
    const res = await fetch('/api/preview', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        input: document.getElementById('inputPath').value,
        recursive: document.getElementById('recursive').checked
      })
    });
    const data = await res.json();
    if (!res.ok) {
      previewList.innerHTML = '<div class="empty-note" style="color:var(--err)">' + esc(data.error || 'Preview failed') + '</div>';
      status.textContent = 'Preview error';
      return;
    }

    if (dynamicStyleEl) dynamicStyleEl.remove();
    dynamicStyleEl = document.createElement('style');
    let css = '';
    const sampleText = document.getElementById('sampleInput').value || 'රු රූ රැ රෑ ක්‍රු ක්‍රූ';

    const itemsHtml = data.fonts.map((f, idx) => {
      const famName = 'PreviewOldFont_' + idx;
      css += `@font-face { font-family: "${famName}"; src: url("/api/font?path=${encodeURIComponent(f.path)}"); }\\n`;
      let badgeCls = 'ok';
      if (f.mode === 'legacy') badgeCls = 'legacy';
      else if (f.issues && f.issues.length > 0) badgeCls = 'repair';

      const issuesHtml = (f.issues && f.issues.length)
        ? '<ul class="issues">' + f.issues.map(i => '<li>' + esc(i) + '</li>').join('') + '</ul>'
        : '';

      const previewText = f.mode === 'legacy'
        ? 'l . w d r q Q (legacy ASCII slots)'
        : sampleText;

      return `
        <div class="font-item">
          <div class="font-top">
            <span class="font-name">${esc(f.file)} ${f.family ? '(' + esc(f.family) + ')' : ''}</span>
            <span class="badge ${badgeCls}">${esc(f.status_label)}</span>
          </div>
          <div class="meta">
            Glyphs: <b>${f.glyph_count}</b> &nbsp;|&nbsp;
            Sinhala cmap: <b>${f.sinhala_cps}</b> &nbsp;|&nbsp;
            Legacy ASCII cmap: <b>${f.legacy_cps}</b> &nbsp;|&nbsp;
            GDEF: <b>${esc(f.gdef_status)}</b> &nbsp;|&nbsp;
            GSUB / රු: <b>${esc(f.ru_status)}</b>
          </div>
          ${issuesHtml}
          <div class="sample-box" data-mode="${esc(f.mode)}" style="font-family: '${famName}', sans-serif;">${esc(previewText)}</div>
        </div>
      `;
    }).join('');

    dynamicStyleEl.textContent = css;
    document.head.appendChild(dynamicStyleEl);
    previewList.innerHTML = itemsHtml || '<div class="empty-note">No fonts found.</div>';
    status.textContent = `Previewed ${data.fonts.length} font(s)`;
  } catch (err) {
    previewList.innerHTML = '<div class="empty-note" style="color:var(--err)">Preview failed: ' + esc(err) + '</div>';
    status.textContent = 'Preview error';
  } finally {
    btn.disabled = false;
  }
}

async function runJob(verifyOnly) {
  const convertBtn = document.getElementById('convertBtn');
  const verifyBtn = document.getElementById('verifyBtn');
  const status = document.getElementById('status');
  const log = document.getElementById('log');

  convertBtn.disabled = true;
  verifyBtn.disabled = true;
  status.textContent = verifyOnly ? 'Verifying...' : 'Converting...';
  log.textContent = 'Running...\\n';

  try {
    const payload = {
      input: document.getElementById('inputPath').value,
      output: document.getElementById('outputPath').value,
      mode: document.getElementById('mode').value,
      encoding: document.getElementById('encoding').value,
      gdef_mode: document.getElementById('gdefMode').value,
      prefix: document.getElementById('prefix').value,
      recursive: document.getElementById('recursive').checked,
      dry_run: document.getElementById('dryRun').checked,
      keep_ascii: document.getElementById('keepAscii').checked,
      force_prefix: document.getElementById('forcePrefix').checked,
      verify_only: verifyOnly,
    };
    const res = await fetch('/api/convert', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    log.textContent = data.log || data.error || 'Done.';
    status.textContent = data.summary || (res.ok ? 'Done' : 'Error');
  } catch (err) {
    log.textContent = 'Request failed: ' + err;
    status.textContent = 'Error';
  } finally {
    convertBtn.disabled = false;
    verifyBtn.disabled = false;
  }
}
</script>
</body>
</html>
"""


def macos_pick(kind: str) -> str:
    if sys.platform != "darwin":
        return ""
    if kind == "file":
        script = 'POSIX path of (choose file with prompt "Select Sinhala Font (.ttf / .otf)")'
    else:
        script = 'POSIX path of (choose folder with prompt "Select Folder")'
    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=False)
    return proc.stdout.strip() if proc.returncode == 0 else ""


class ConverterHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, data: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            downloads = str(Path.home() / "Downloads")
            default_out = str(Path.home() / "Downloads" / "fixed_uni")
            html = HTML_PAGE.replace("__DEFAULT_INPUT__", downloads).replace("__DEFAULT_OUTPUT__", default_out)
            body = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path.startswith("/api/pick"):
            kind = "file" if "kind=file" in self.path else "folder"
            self._send_json({"path": macos_pick(kind)})
            return

        if self.path.startswith("/api/font"):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            raw_path = qs.get("path", [""])[0]
            fp = Path(raw_path)
            if not fp.is_file() or fp.suffix.lower() not in converter.FONT_EXTENSIONS:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            data = fp.read_bytes()
            mime = "font/otf" if fp.suffix.lower() == ".otf" else "font/ttf"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"error": "Invalid JSON"}, HTTPStatus.BAD_REQUEST)
            return

        if self.path == "/api/open":
            out_dir = Path(str(payload.get("path", ""))).expanduser()
            out_dir.mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(out_dir)])
            self._send_json({"ok": True})
            return

        if self.path == "/api/preview":
            in_path = Path(str(payload.get("input", "")).strip()).expanduser()
            if not in_path.exists():
                self._send_json({"error": f"Input path not found: {in_path}"}, HTTPStatus.BAD_REQUEST)
                return
            fonts = converter.discover_fonts(in_path, bool(payload.get("recursive", False)))
            if not fonts:
                self._send_json({"error": f"No .ttf/.otf font files found in: {in_path}"}, HTTPStatus.BAD_REQUEST)
                return
            previews = [converter.inspect_font_status(fp) for fp in fonts[:100]]
            self._send_json({"fonts": previews, "total": len(fonts)})
            return

        if self.path == "/api/convert":
            in_path = Path(str(payload.get("input", "")).strip()).expanduser()
            out_dir = Path(str(payload.get("output", "fixed_uni")).strip()).expanduser()
            if not in_path.exists():
                self._send_json({"error": f"Input path not found: {in_path}"}, HTTPStatus.BAD_REQUEST)
                return

            fonts = converter.discover_fonts(in_path, bool(payload.get("recursive", False)))
            if not fonts:
                self._send_json({"error": f"No .ttf/.otf font files found in: {in_path}"}, HTTPStatus.BAD_REQUEST)
                return

            lines = [f"Found {len(fonts)} font(s).\n"]
            ok_count = warn_count = err_count = 0
            for fp in fonts:
                res = converter.process_font(
                    in_path=fp,
                    out_dir=out_dir,
                    prefix=str(payload.get("prefix", "UNI-")).strip() or "UNI-",
                    gdef_mode=str(payload.get("gdef_mode", "marks")),
                    include_rakar_long=True,
                    force_context_rule=False,
                    add_dflt=True,
                    force_prefix=bool(payload.get("force_prefix", False)),
                    dry_run=bool(payload.get("dry_run", False)),
                    verify_only=bool(payload.get("verify_only", False)),
                    mode=str(payload.get("mode", "auto")),
                    encoding=str(payload.get("encoding", "auto")),
                    custom_map_path=None,
                    keep_ascii=bool(payload.get("keep_ascii", False)),
                )
                status = str(res["status"]).upper()
                if res["status"] in ("ok", "dry-run"):
                    ok_count += 1
                elif res["status"] == "warn":
                    warn_count += 1
                else:
                    err_count += 1
                out_name = f" -> {Path(str(res['output'])).name}" if res["output"] else ""
                lines.append(f"[{status}] {fp.name}{out_name}")
                for act in res["actions"]:
                    lines.append(f"  + {act}")
                for w in res["warnings"]:
                    lines.append(f"  ! WARNING: {w}")
                for iss in res["verify_issues"]:
                    lines.append(f"  ! VERIFY: {iss}")
                lines.append("")

            summary = f"{ok_count} succeeded, {warn_count} warnings, {err_count} failed"
            lines.append(f"Summary: {summary}")
            self._send_json({"log": "\n".join(lines), "summary": summary})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), ConverterHandler)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"Sinhala Font Converter UI running at {url}")
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
