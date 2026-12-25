"""End-to-end check of the study app: one full participant session in headless Chrome
(Chrome DevTools Protocol), then the export from the backend. Prints OK when the export
holds the consent, the demographics, 6 STS-AD and 3 NASA-TLX answers and the Space presses.

  python tools/study_e2e.py --url "http://127.0.0.1:5173/?study" --api http://127.0.0.1:8000 --token dev-token

Needs Chrome and the websocket-client package; the study backend and the Vite dev
server must be running (backend/study_api.py, hmi). Presses Space at fixed clip times.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket  # pip install websocket-client (not in requirements-dev: manual check, not a CI test)

from record_hmi_gif import find_chrome


class Page:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.id = 0

    def cmd(self, method, **params):
        self.id += 1
        self.ws.send(json.dumps({"id": self.id, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.id:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m.get("result", {})

    def js(self, expr):
        r = self.cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")

    def space(self):
        self.cmd("Input.dispatchKeyEvent", type="keyDown", key=" ", code="Space", windowsVirtualKeyCode=32, text=" ")
        self.cmd("Input.dispatchKeyEvent", type="keyUp", key=" ", code="Space", windowsVirtualKeyCode=32)

    def shot(self, path):
        import base64
        Path(path).write_bytes(base64.b64decode(self.cmd("Page.captureScreenshot", format="png")["data"]))


CLICK = """(() => { const b = [...document.querySelectorAll('button')].find(b => b.textContent.includes(%r) && !b.disabled);
  if (!b) return false; b.click(); return true; })()"""

# React-controlled inputs need the native setter + an input event
SET = """(() => { const el = document.querySelector(%r); const proto = Object.getPrototypeOf(el);
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, %r);
  el.dispatchEvent(new Event('input', {bubbles: true})); return true; })()"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--api", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--shots", default="e2e_shots")
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--reload", action="store_true", help="reload the page once in the middle of clip 2")
    a = ap.parse_args()
    shots = Path(a.shots)
    shots.mkdir(exist_ok=True)
    prof = tempfile.mkdtemp()
    chrome = subprocess.Popen([a.chrome or find_chrome(), "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={prof}",
                               "--window-size=1440,1000", "--autoplay-policy=no-user-gesture-required", "about:blank"])
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
                pg = next(t for t in tabs if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        p = Page(pg["webSocketDebuggerUrl"])
        p.cmd("Page.enable")
        p.cmd("Runtime.enable")
        p.cmd("Emulation.setDeviceMetricsOverride", width=1440, height=1000, deviceScaleFactor=1, mobile=False)
        p.cmd("Page.navigate", url=a.url)
        time.sleep(3)
        h1 = lambda: p.js("document.querySelector('h1')?.textContent ?? ''")
        log = []
        clips_seen = []
        n_shot = 0
        reloaded = False
        t_end = time.time() + 600
        while time.time() < t_end:
            title = h1()
            if p.js("!!document.querySelector('.study-clip')"):
                # a clip is playing: press Space at ~5 s and ~14.5 s of clip time
                label = p.js("document.querySelector('.study-clip-bar span').textContent")
                clips_seen.append(label)
                start = time.time()
                pressed = []
                while p.js("!!document.querySelector('.study-clip')"):
                    el = time.time() - start
                    if a.reload and not reloaded and label.startswith("Clip 2") and el > 8:
                        reloaded = True
                        p.cmd("Page.reload")
                        time.sleep(3)
                        log.append("reloaded the page")
                        break
                    if (el > 5 and len(pressed) == 0) or (el > 14.5 and len(pressed) == 1):
                        p.space()
                        pressed.append(round(el, 1))
                    if 9 < el < 9.6 and n_shot < 3:
                        n_shot += 1
                        p.shot(shots / f"clip_{len(clips_seen)}.png")
                    time.sleep(0.25)
                log.append(f"{label}: played {time.time() - start:.1f} s, Space at {pressed}")
                continue
            if title.startswith("Study on automated"):
                p.shot(shots / "consent.png")
                p.js("document.querySelectorAll('input[type=checkbox]').forEach(c => c.click())")
                time.sleep(0.3)
                assert p.js(CLICK % "I agree")
                log.append("consent")
            elif title == "About you":
                p.js(SET % ("input[type=number]", "27"))
                p.js(SET % ("input[type=number]:nth-of-type(1)", "27"))
                p.js("""(() => { const ins = document.querySelectorAll('input[type=number]');
                       const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                       set.call(ins[0], '27'); ins[0].dispatchEvent(new Event('input', {bubbles: true}));
                       set.call(ins[1], '8'); ins[1].dispatchEvent(new Event('input', {bubbles: true}));
                       document.querySelectorAll('fieldset').forEach(f => f.querySelector('input[type=radio]').click()); })()""")
                time.sleep(0.3)
                p.shot(shots / "demographics.png")
                assert p.js(CLICK % "Continue"), "demographics continue disabled"
                log.append("demographics")
            elif title == "Instructions":
                p.shot(shots / "instructions.png")
                assert p.js(CLICK % "Start the practice")
            elif title.startswith("Block"):
                log.append(title)
                assert p.js(CLICK % "Continue")
            elif title.startswith("Clip") or title.startswith("Practice"):
                if not p.js(CLICK % "Play the clip"):  # still loading
                    time.sleep(0.2)
                    continue
            elif title.startswith("About the clip"):
                p.js("document.querySelectorAll('table.likert tbody tr').forEach((tr, i) => tr.querySelectorAll('input')[(i * 2) % 7].click())")
                time.sleep(0.3)
                if not (shots / "sts.png").exists():
                    p.shot(shots / "sts.png")
                assert p.js(CLICK % "Continue"), "sts continue disabled"
                log.append("sts")
            elif title == "About this block":
                # click each slider at a different position (real mouse events, so 'touched' is set)
                rects = p.js("[...document.querySelectorAll('input[type=range]')].map(r => { const b = r.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })")
                for i, (x, y, w, hh) in enumerate(rects):
                    p.cmd("Runtime.evaluate", expression=f"document.querySelectorAll('input[type=range]')[{i}].scrollIntoView({{block: 'center'}})")
                    b = p.js(f"(() => {{ const b = document.querySelectorAll('input[type=range]')[{i}].getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; }})()")
                    cx, cy = b[0] + b[2] * (0.1 + 0.15 * i), b[1] + b[3] / 2
                    for t in ("mousePressed", "mouseReleased"):
                        p.cmd("Input.dispatchMouseEvent", type=t, x=cx, y=cy, button="left", clickCount=1)
                time.sleep(0.3)
                if not (shots / "tlx.png").exists():
                    p.shot(shots / "tlx.png")
                assert p.js(CLICK % "Continue"), "tlx continue disabled"
                log.append("tlx")
            elif title.startswith("Thank you"):
                time.sleep(2)
                p.shot(shots / "done.png")
                text = p.js("document.body.innerText")
                log.append("done: " + text.replace("\n", " | "))
                break
            else:
                time.sleep(0.5)
                continue
            time.sleep(0.6)
        print("\n".join(log))
        req = urllib.request.Request(f"{a.api}/api/export", headers={"Authorization": f"Bearer {a.token}"})
        d = json.load(urllib.request.urlopen(req))
        Path(shots / "export.json").write_text(json.dumps(d, indent=1))
        s = d["sessions"][-1]
        pid = s["pid"]
        qs = [q for q in d["questionnaires"] if q["pid"] == pid]
        evs = [e["data"] for e in d["events"] if e["pid"] == pid]
        tk = [e for e in evs if e["type"] == "takeover"]
        print("\nEXPORT:", pid, "rotation", s["rotation"], "completed", s["completed"])
        print("consent:", s["consent"])
        print("demographics:", s["demographics"])
        print("questionnaires:", [(q["kind"], q["block"], q["sat"], q["clip"]) for q in qs])
        print("events:", len(evs), {t: sum(e["type"] == t for e in evs) for t in sorted({e["type"] for e in evs})})
        ends = [e for e in evs if e["type"] == "clip_end"]
        print("playback:", [(e["clip"], f"{e['frames_shown']}/{e['frame'] + 1}", f"max gap {e['max_gap_ms']} ms") for e in ends])
        print("takeovers:", [(e["clip"], e["sat"], e["block"], e["frame"], e["t_clip"], e["action"]) for e in tk])
        ok = (s["consent"] and s["demographics"] and s["completed"] and sum(q["kind"] == "sts_ad" for q in qs) == 6
              and sum(q["kind"] == "nasa_tlx" for q in qs) == 3 and len(tk) >= 12)
        starts = [e["clip"] for e in evs if e["type"] == "clip_start" and not e.get("practice")]
        print("clip starts:", {c: starts.count(c) for c in starts})
        ok = ok and sorted(starts.count(c) for c in set(starts)) == [1] * 5 + [2 if a.reload else 1]
        print("E2E", "OK" if ok else "FAILED")
        return 0 if ok else 1
    finally:
        chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
