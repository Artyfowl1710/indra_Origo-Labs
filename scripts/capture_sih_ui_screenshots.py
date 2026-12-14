"""Capture live screenshots of the running SIH Indra Electron web UI via Chrome CDP."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import websockets

ROOT = Path(__file__).resolve().parent.parent
CHROME_CANDIDATES = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
]


def _find_browser() -> Path:
    for p in CHROME_CANDIDATES:
        if p.is_file():
            return p
    raise FileNotFoundError("Chrome/Edge binary not found.")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _latest_sih_port() -> int:
    log = ROOT / "logs" / "origo-product-backend.log"
    if not log.is_file():
        raise FileNotFoundError("logs/origo-product-backend.log missing")
    txt = log.read_text(encoding="utf-8", errors="replace")
    matches = re.findall(r"INDRA_DASHBOARD_READY port=(\d+)", txt)
    if not matches:
        raise RuntimeError("No INDRA_DASHBOARD_READY port found in log.")
    return int(matches[-1])


async def _capture(base_url: str, out_dir: Path, browser: Path) -> list[dict[str, Any]]:
    cdp_port = _free_port()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile_dir:
        proc = subprocess.Popen(
            [
                str(browser),
                "--headless=new",
                f"--remote-debugging-port={cdp_port}",
                f"--user-data-dir={profile_dir}",
                "--window-size=1440,1040",
                "--disable-gpu",
                "--no-proxy-server",
                "--no-first-run",
                "--no-default-browser-check",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            deadline = time.time() + 15.0
            with httpx.Client(trust_env=False, timeout=2.0) as hc:
                while time.time() < deadline:
                    try:
                        r = hc.get(f"http://127.0.0.1:{cdp_port}/json")
                        if r.status_code == 200:
                            for t in r.json():
                                if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                                    ws_url = t["webSocketDebuggerUrl"]
                                    break
                        if ws_url:
                            break
                    except Exception:
                        pass
                    await asyncio.sleep(0.25)
            if not ws_url:
                raise RuntimeError("CDP endpoint unavailable.")

            shots: list[dict[str, Any]] = []
            async with websockets.connect(ws_url, max_size=32 * 1024 * 1024, proxy=None) as ws:
                msg_id = {"n": 0}
                js_errors: list[str] = []
                console_errors: list[str] = []

                async def cdp(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
                    msg_id["n"] += 1
                    cid = msg_id["n"]
                    await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=20.0)
                        pkt = json.loads(raw)
                        if pkt.get("method") == "Runtime.exceptionThrown":
                            desc = pkt.get("params", {}).get("exceptionDetails", {}).get("text", "")
                            js_errors.append(desc)
                        elif pkt.get("method") == "Runtime.consoleAPICalled":
                            p = pkt.get("params", {})
                            if p.get("type") == "error":
                                args = [str(a.get("value") or a.get("description") or "") for a in (p.get("args") or [])]
                                msg = " ".join(args).strip()
                                if msg and "WebSocket" not in msg:
                                    console_errors.append(msg[:240])
                        elif pkt.get("id") == cid:
                            if "error" in pkt:
                                raise RuntimeError(f"CDP {method} error: {pkt['error']}")
                            return pkt.get("result") or {}

                await cdp("Page.enable")
                await cdp("Runtime.enable")
                await cdp("Emulation.setDeviceMetricsOverride", {
                    "width": 1440,
                    "height": 1040,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                })

                # 1. Overview
                await cdp("Page.navigate", {"url": f"{base_url}/overview"})
                await asyncio.sleep(2.2)
                s1 = await cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                p1 = out_dir / "sih_01_overview.png"
                p1.write_bytes(base64.b64decode(s1["data"]))
                shots.append({"name": p1.name, "bytes": p1.stat().st_size})

                # 2. Navigate to /nexus and exercise Allow-for-Me + Schedule + Offline Demo
                await cdp("Runtime.evaluate", {
                    "expression": "document.querySelector('a[href=\"/nexus\"]')?.click()",
                    "returnByValue": True,
                })
                await asyncio.sleep(1.8)

                # Test Phase 4C Org RBAC rule creation + Allow-for-Me mode
                await cdp("Runtime.evaluate", {
                    "expression": """(() => {
                        const buttons = [...document.querySelectorAll('button')];
                        const addAclBtn = buttons.find(b => b.textContent && b.textContent.includes('Add / Update Rule'));
                        if (addAclBtn && !addAclBtn.disabled) addAclBtn.click();
                        const sel = document.getElementById('sih-permission-mode');
                        if (sel) {
                            const setter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set;
                            setter.call(sel, 'allow_for_me_session');
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    })()""",
                    "returnByValue": True,
                })
                await asyncio.sleep(0.9)
                await cdp("Runtime.evaluate", {
                    "expression": """(() => {
                        const buttons = [...document.querySelectorAll('button')];
                        const saveBtn = buttons.find(b => b.textContent && b.textContent.includes('Save Schedule'));
                        if (saveBtn && !saveBtn.disabled) {
                            saveBtn.click();
                            return true;
                        }
                        return false;
                    })()""",
                    "returnByValue": True,
                })
                await asyncio.sleep(1.5)
                await cdp("Runtime.evaluate", {
                    "expression": """(() => {
                        const buttons = [...document.querySelectorAll('button')];
                        const demoBtn = buttons.find(b => b.textContent && b.textContent.includes('Offline Demo'));
                        if (demoBtn && !demoBtn.disabled) {
                            demoBtn.click();
                            return true;
                        }
                        return false;
                    })()""",
                    "returnByValue": True,
                })
                await asyncio.sleep(3.5)

                status_eval = await cdp("Runtime.evaluate", {
                    "expression": "document.querySelector('main p[role=\"status\"]')?.textContent || ''",
                    "returnByValue": True,
                })

                # Capture upper section from top of main view (KPI strip + Benchmarks + Allow-for-Me)
                await cdp("Runtime.evaluate", {
                    "expression": """(() => {
                        const main = document.querySelector('main');
                        if (main) main.scrollTop = 0;
                        window.scrollTo(0, 0);
                        document.querySelector('main h1')?.scrollIntoView({block:'start'});
                    })()""",
                    "returnByValue": True,
                })
                await asyncio.sleep(0.6)
                s2 = await cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                p2 = out_dir / "sih_02_nexus_overview_allow_for_me.png"
                p2.write_bytes(base64.b64decode(s2["data"]))
                shots.append({"name": p2.name, "bytes": p2.stat().st_size, "status": status_eval.get("result", {}).get("value")})

                # Scroll cleanly to Org RBAC + Allow for Me panel
                await cdp("Runtime.evaluate", {
                    "expression": """(() => {
                        const headings = [...document.querySelectorAll('main h2, main h3')];
                        const target = headings.find(h => (h.textContent || '').includes('Org RBAC & Privacy Shield'))
                            || headings.find(h => (h.textContent || '').includes('Observed Buildathon Benchmarks'));
                        if (target) target.scrollIntoView({block:'start'});
                    })()""",
                    "returnByValue": True,
                })
                await asyncio.sleep(0.6)
                s2b = await cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                p2b = out_dir / "sih_02b_nexus_benchmarks_allow_for_me.png"
                p2b.write_bytes(base64.b64decode(s2b["data"]))
                shots.append({"name": p2b.name, "bytes": p2b.stat().st_size})

                # Scroll cleanly to Scheduler + Proof Card + Failure Museum lower panels
                await cdp("Runtime.evaluate", {
                    "expression": """(() => {
                        const headings = [...document.querySelectorAll('main h2, main h3')];
                        const target = headings.find(h => (h.textContent || '').includes('Local-to-Cloud Cron Scheduler')) || headings[headings.length - 1];
                        if (target) target.scrollIntoView({block:'start'});
                    })()""",
                    "returnByValue": True,
                })
                await asyncio.sleep(0.6)
                s3 = await cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                p3 = out_dir / "sih_03_nexus_scheduler_proof_museum.png"
                p3.write_bytes(base64.b64decode(s3["data"]))
                shots.append({"name": p3.name, "bytes": p3.stat().st_size})

                # 3. Chat with Allow-for-Me selector (wait for gateway handshake or max 5s)
                await cdp("Runtime.evaluate", {
                    "expression": "document.querySelector('a[href=\"/chat\"]')?.click()",
                    "returnByValue": True,
                })
                for _ in range(10):
                    await asyncio.sleep(0.5)
                    rdy = await cdp("Runtime.evaluate", {
                        "expression": "Boolean(document.querySelector('textarea[aria-label=\"Message INDRA\"]') && !document.querySelector('textarea[aria-label=\"Message INDRA\"]').disabled)",
                        "returnByValue": True,
                    })
                    if rdy.get("result", {}).get("value"):
                        break
                await asyncio.sleep(0.8)
                s4 = await cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                p4 = out_dir / "sih_04_chat_allow_for_me.png"
                p4.write_bytes(base64.b64decode(s4["data"]))
                shots.append({"name": p4.name, "bytes": p4.stat().st_size})

            if js_errors or console_errors:
                raise RuntimeError(f"Uncaught UI errors: js={js_errors} console={console_errors}")
            return shots
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


def main() -> int:
    port = _latest_sih_port()
    out_dir = ROOT / "outputs" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    browser = _find_browser()
    shots = asyncio.run(_capture(f"http://127.0.0.1:{port}", out_dir, browser))
    print(json.dumps({"port": port, "screenshots": shots}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
