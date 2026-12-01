"""Render the FobGuard social media graphics.

Each post is a small HTML page (brand CSS + product screenshots in device
frames) rendered to PNG at the platform's native size with Playwright.

    python3 marketing/build_social.py          # writes marketing/social/*.png

Screenshots come from marketing/screens/ (real product UI running on
simulated RF data); every graphic that shows an alert says so in a footnote.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCREENS = HERE / "screens"
OUT = HERE / "social"
BUILD = HERE / ".build"
LOGO = HERE / "assets" / "anankos-logo-1.png"

CSS = r"""
:root{--ink:#0b0c0a;--g900:#161815;--g700:#2e312c;--g400:#8a8d86;--g300:#b3b5ae;--white:#f5f4ef;
  --green:#8fbf5a;--olive:#4e5540;--tan:#c9b48a;--red:#d64545;--amber:#e08a2b;
  --sans:"Inter",system-ui,sans-serif;--mono:"JetBrains Mono",ui-monospace,monospace}
*{box-sizing:border-box;margin:0}
html,body{width:var(--w);height:var(--h);overflow:hidden;background:var(--ink)}
body{color:var(--white);font-family:var(--sans);position:relative}
.bg{position:absolute;inset:0;
  background-image:linear-gradient(rgba(143,191,90,.06) 1px,transparent 1px),linear-gradient(90deg,rgba(143,191,90,.06) 1px,transparent 1px);
  background-size:54px 54px;mask-image:radial-gradient(ellipse at 50% 40%,#000 30%,transparent 85%)}
.glow{position:absolute;border-radius:50%;filter:blur(120px);opacity:.45}
.frame{position:absolute;inset:0;padding:var(--pad);display:flex;flex-direction:column}
.eyebrow{font:500 var(--eb,20px)/1 var(--mono);letter-spacing:.32em;color:var(--green);text-transform:uppercase;display:flex;gap:14px;align-items:center}
.eyebrow .dot{width:10px;height:10px;border-radius:50%;background:var(--green);box-shadow:0 0 14px var(--green)}
h1{font-weight:800;letter-spacing:-.03em;line-height:.98;font-size:var(--h1)}
h1 em{font-style:normal;color:var(--green)}
h1 .red{color:#ff7a6e}
.sub{font-size:var(--sub,28px);line-height:1.35;color:var(--g300);max-width:var(--subw,30ch)}
.chips{display:flex;flex-wrap:wrap;gap:12px}
.chip{font:500 18px/1 var(--mono);letter-spacing:.08em;padding:12px 16px;border:1.5px solid var(--olive);border-radius:999px;color:var(--white);background:rgba(22,24,21,.7)}
.chip b{color:var(--green);font-weight:500}
.footer{display:flex;align-items:center;gap:16px;margin-top:auto}
.footer img{width:var(--logo,64px);height:var(--logo,64px);border-radius:50%}
.footer .brand{font:600 var(--fb,22px)/1.1 var(--mono);letter-spacing:.28em}
.footer .tag{font:400 var(--ft,16px)/1.3 var(--mono);color:var(--g400);letter-spacing:.06em}
.footer .spacer{flex:1}
.note{font:400 14px/1 var(--mono);color:var(--g400);letter-spacing:.06em}
.hud{font:500 15px/1 var(--mono);color:var(--g400);letter-spacing:.14em;text-transform:uppercase}
.hud b{color:var(--green);font-weight:500}

/* device frames */
.tv{background:#050605;border-radius:18px;padding:14px;box-shadow:0 0 0 2px #2a2d28,0 40px 90px rgba(0,0,0,.65)}
.tv img{display:block;width:100%;border-radius:6px}
.tv-stand{width:24%;height:18px;margin:0 auto;background:linear-gradient(#1a1c19,#0c0d0b);border-radius:0 0 10px 10px}
.browser{background:#161815;border-radius:14px;overflow:hidden;box-shadow:0 0 0 1.5px #2e312c,0 40px 90px rgba(0,0,0,.65)}
.browser .bar{height:44px;display:flex;align-items:center;gap:9px;padding:0 18px;background:#1f221e;border-bottom:1px solid #2e312c}
.browser .bar i{width:12px;height:12px;border-radius:50%;background:#3a3d37}
.browser .bar span{margin-left:16px;font:400 15px var(--mono);color:var(--g400);background:#161815;padding:6px 14px;border-radius:8px}
.browser img{display:block;width:100%}
.device{background:#050605;border-radius:var(--r,54px);padding:var(--bz,16px);box-shadow:0 0 0 2px #2a2d28,0 40px 90px rgba(0,0,0,.7)}
.device img{display:block;width:100%;border-radius:calc(var(--r,54px) - var(--bz,16px))}
.crop{overflow:hidden}
.crop img{display:block}
.shot-label{font:500 16px/1 var(--mono);letter-spacing:.22em;text-transform:uppercase;color:var(--g400);margin-bottom:14px}
.arrow{font:300 72px/1 var(--sans);color:var(--green)}
.num{font:600 22px/1 var(--mono);letter-spacing:.3em;color:var(--green)}
.big-num{font:800 260px/0.8 var(--sans);letter-spacing:-.06em;color:transparent;-webkit-text-stroke:2px rgba(143,191,90,.35)}
.callout{border-left:4px solid var(--green);padding:18px 22px;background:rgba(143,191,90,.08);font-size:30px;line-height:1.3;font-weight:600}
.callout span{display:block;font:500 16px/1 var(--mono);letter-spacing:.24em;color:var(--green);margin-bottom:10px}
.cta{display:inline-flex;align-items:center;gap:14px;background:var(--green);color:#0b0c0a;font-weight:800;font-size:30px;padding:20px 30px;border-radius:14px}
"""

HEAD = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>{css}</style><style>:root{{--w:{w}px;--h:{h}px;{vars}}}</style></head><body>
<div class="bg"></div>{body}</body></html>"""


def img(name: str) -> str:
    return (SCREENS / name).as_uri()


def footer(note: bool = True, tag: str = "Passive RF theft detection for dealerships") -> str:
    n = '<span class="note">Simulated demo data shown</span>' if note else ""
    return f"""<div class="footer"><img src="{LOGO.as_uri()}" alt="">
      <div><div class="brand">ANANKOS</div><div class="tag">{tag}</div></div><span class="spacer"></span>{n}</div>"""


def eyebrow(text: str = "Anankos FobGuard") -> str:
    return f'<div class="eyebrow"><span class="dot"></span>{text}</div>'


def glow(x, y, size, color) -> str:
    return f'<div class="glow" style="left:{x}px;top:{y}px;width:{size}px;height:{size}px;background:{color}"></div>'


POSTS: list[dict] = []

# Crop of the dashboard's "Live RF activity" panel (CSS px of the 1280-wide page, scaled)
FEED_SCALE = 0.95
FEED_W = round(1280 * FEED_SCALE)
FEED_X = round(853 * FEED_SCALE)
FEED_Y = round(566 * FEED_SCALE)


def viz(kind: str) -> str:
    """Simple signal diagrams for the carousel (illustrative, not measured data)."""
    import random
    rnd = random.Random(kind)
    W, H = 920, 230
    lab = 'font-family="JetBrains Mono,monospace" font-size="15" letter-spacing="2.5"'

    def train(x0, y, bits, h=34, col="#8fbf5a", unit=9):
        out, x = [], x0
        for b in bits:
            w1, w2 = (unit, 2 * unit) if b else (2 * unit, unit)
            out.append(f'<rect x="{x}" y="{y}" width="{w1}" height="{h}" fill="{col}" rx="1.5"/>')
            x += w1 + w2
        return "".join(out), x

    bits = [rnd.randint(0, 1) for _ in range(28)]
    if kind == "block":
        t, _ = train(40, 150, bits, col="#8fbf5a")
        pts = " ".join(f"{x},{110 + rnd.uniform(-55, 55):.0f}" for x in range(30, 900, 6))
        body = (f'{t}<polyline points="{pts}" fill="none" stroke="#ff7a6e" stroke-width="3" opacity=".9"/>'
                f'<text x="40" y="30" fill="#ff7a6e" {lab}>JAMMER: CONSTANT NOISE</text>'
                f'<text x="40" y="215" fill="#8fbf5a" {lab}>YOUR REMOTE: "LOCK" (NEVER HEARD BY THE CAR)</text>')
    elif kind == "copy":
        t1, _ = train(40, 50, bits)
        t2, _ = train(40, 150, bits, col="#ff7a6e")
        body = (f'{t1}{t2}<text x="40" y="34" fill="#8fbf5a" {lab}>ORIGINAL PRESS · 6:02 PM</text>'
                f'<text x="40" y="134" fill="#ff7a6e" {lab}>PLAYED BACK · 6:19 PM</text>'
                f'<text x="760" y="215" fill="#b3b5ae" {lab}>= SAME CODE</text>')
    elif kind == "relay":
        def box(x, label, col):
            return (f'<rect x="{x}" y="70" width="150" height="90" rx="12" fill="none" stroke="{col}" stroke-width="3"/>'
                    f'<text x="{x + 75}" y="122" fill="{col}" text-anchor="middle" {lab}>{label}</text>')
        body = (box(20, "KEY", "#8fbf5a") + box(385, "RELAY", "#ff7a6e") + box(750, "CAR", "#f5f4ef")
                + '<line x1="170" y1="115" x2="385" y2="115" stroke="#ff7a6e" stroke-width="3" stroke-dasharray="10 9"/>'
                + '<line x1="535" y1="115" x2="750" y2="115" stroke="#ff7a6e" stroke-width="3" stroke-dasharray="10 9"/>'
                + f'<text x="20" y="40" fill="#b3b5ae" {lab}>KEY ROOM</text>'
                + f'<text x="750" y="40" fill="#b3b5ae" {lab}>THE LOT</text>'
                + '<line x1="270" y1="20" x2="270" y2="210" stroke="#4e5540" stroke-width="10"/>'
                + f'<text x="285" y="210" fill="#8a8d86" {lab}>WALL</text>')
    else:  # scan
        rows = []
        for i in range(6):
            t, _ = train(40, 6 + i * 32, [rnd.randint(0, 1) for _ in range(28)], h=20,
                         col="#ff7a6e" if i % 2 else "#e08a2b")
            rows.append(f'<g opacity="{1 - i * 0.12:.2f}">{t}</g>')
        body = "".join(rows) + f'<text x="40" y="226" fill="#b3b5ae" {lab}>EACH ROW: A DIFFERENT GUESSED CODE</text>'
    return f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block">{body}</svg>'


def post(name, w, h, body, vars_=""):
    POSTS.append({"name": name, "w": w, "h": h, "html": HEAD.format(css=CSS, w=w, h=h, vars=vars_, body=body)})


# 1 ─ hero, portrait feed (Instagram / LinkedIn / Facebook) ────────────────────
post("01-your-lot-never-sleeps", 1080, 1350, f"""
{glow(560, 560, 640, '#b3261e')}{glow(-200, -120, 520, '#4e5540')}
<div class="frame" style="gap:28px">
  {eyebrow()}
  <h1>Your lot never sleeps.<br><em>Neither do we.</em></h1>
  <p class="sub">FobGuard listens for the radio tricks used to steal cars from dealer lots, and tells your team exactly what to do, in plain English.</p>
  <div><div class="tv"><img src="{img('08-board-theft-alert.png')}"></div><div class="tv-stand"></div></div>
  <div class="chips"><span class="chip"><b>●</b> Signal blocking</span><span class="chip"><b>●</b> Copied key codes</span>
    <span class="chip"><b>●</b> Relay attacks</span><span class="chip"><b>●</b> Code scanning</span></div>
  {footer()}
</div>""", "--pad:64px;--h1:84px;--sub:28px;--subw:36ch")

# 2 ─ hook, square ──────────────────────────────────────────────────────────────
post("02-they-need-your-signal", 1080, 1080, f"""
{glow(620, 520, 560, '#b3261e')}
<div class="frame" style="gap:30px">
  {eyebrow()}
  <h1>Thieves don't need your keys.<br><span class="red">They need your signal.</span></h1>
  <div class="browser crop" style="height:470px"><div class="bar"><i></i><i></i><i></i><span>fobguard.local · Live</span></div>
    <img src="{img('01-dashboard-theft-alert.png')}"></div>
  {footer()}
</div>""", "--pad:64px;--h1:78px")

# 3 ─ before/after, landscape (LinkedIn / X) ────────────────────────────────────
post("03-radio-noise-to-plain-english", 1200, 675, f"""
{glow(760, 160, 480, '#b3261e')}
<div class="frame" style="gap:26px">
  {eyebrow()}
  <h1>Radio noise in. <em>Plain English out.</em></h1>
  <div style="display:grid;grid-template-columns:1fr auto 1.25fr;gap:26px;align-items:center;flex:1;min-height:0">
    <div><div class="shot-label">What the radio hears</div>
      <div class="browser crop" style="height:300px;position:relative"><div class="bar" style="height:30px"><i></i><i></i><i></i><span style="font-size:12px;padding:3px 10px">Live RF activity</span></div>
        <div style="position:absolute;left:0;top:30px;right:0;bottom:0;overflow:hidden">
          <img src="{img('01-dashboard-theft-alert.png')}" style="position:absolute;width:{FEED_W}px;max-width:none;left:-{FEED_X}px;top:-{FEED_Y}px"></div></div></div>
    <div class="arrow">→</div>
    <div><div class="shot-label">What your team sees</div>
      <div class="tv" style="padding:9px"><img src="{img('08-board-theft-alert.png')}"></div></div>
  </div>
  {footer(tag="Passive RF theft detection for dealerships")}
</div>""", "--pad:46px;--h1:60px;--logo:44px;--fb:17px;--ft:13px;--eb:15px")

# 4 ─ all clear, square ─────────────────────────────────────────────────────────
post("04-green-means-go-home", 1080, 1080, f"""
{glow(380, 420, 620, '#4e7a2a')}
<div class="frame" style="gap:24px">
  {eyebrow("End-of-day check")}
  <h1><em>Green</em> means<br>go home.</h1>
  <p class="sub">One glance tells the closing manager the lot is quiet. FobGuard keeps listening all night.</p>
  <div style="width:86%"><div class="tv"><img src="{img('07-board-all-clear.png')}"></div><div class="tv-stand"></div></div>
  {footer(note=False)}
</div>""", "--pad:64px;--h1:96px;--sub:28px")

# 5 ─ every alert has a plan, square ────────────────────────────────────────────
post("05-every-alert-has-a-plan", 1080, 1080, f"""
{glow(560, 380, 600, '#b3261e')}
<div class="frame" style="gap:28px">
  {eyebrow("Built for the sales floor")}
  <h1>Every alert comes<br>with <em>a plan.</em></h1>
  <div class="tv crop" style="height:430px"><img src="{img('09-board-being-handled.png')}" style="width:100%"></div>
  <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:18px">
    <div class="callout" style="font-size:24px"><span>01</span>What's happening</div>
    <div class="callout" style="font-size:24px"><span>02</span>Where, in your words</div>
    <div class="callout" style="font-size:24px"><span>03</span>Who's on it</div>
  </div>
  {footer()}
</div>""", "--pad:64px;--h1:84px")

# 6 ─ story, vertical (IG / FB stories, Reels cover) ────────────────────────────
post("06-story-know-before-its-gone", 1080, 1920, f"""
{glow(300, 900, 760, '#b3261e')}{glow(-200, -100, 600, '#4e5540')}
<div class="frame" style="gap:34px;align-items:flex-start">
  {eyebrow()}
  <h1>Know before<br>the car is <span class="red">gone.</span></h1>
  <p class="sub" style="max-width:28ch">A stored key starts talking at 2&nbsp;a.m.? The screen in your office says so, and says what to&nbsp;do.</p>
  <div class="device" style="width:520px;--r:42px;--bz:14px;align-self:center"><img src="{img('12-board-tablet-key-room.png')}"></div>
  <div class="cta">Request a briefing →</div>
  {footer()}
</div>""", "--pad:150px 84px 250px;--h1:118px;--sub:34px;--eb:24px")  # story UI safe zones

# 7 ─ technical buyers, landscape ───────────────────────────────────────────────
post("07-built-for-the-floor-tuned-by-pros", 1200, 675, f"""
{glow(700, 300, 520, '#4e5540')}
<div class="frame" style="display:grid;grid-template-columns:450px 1fr;gap:36px;align-items:center">
  <div style="display:flex;flex-direction:column;gap:22px;height:100%">
    {eyebrow()}
    <h1>Simple on the&nbsp;floor.<br><em>Serious</em> under the&nbsp;hood.</h1>
    <div style="display:flex;flex-direction:column;gap:12px;font-size:20px;color:var(--g300)">
      <div>▸ Finds and installs its own drivers</div>
      <div>▸ One-click antenna switching</div>
      <div>▸ Antenna health checks</div>
      <div>▸ Audit log of every change</div>
      <div>▸ Receive-only: never transmits</div>
    </div>
    {footer(note=False, tag="Anankos FobGuard")}
  </div>
  <div class="browser crop" style="height:560px"><div class="bar"><i></i><i></i><i></i><span>Hardware &amp; System</span></div>
    <img src="{img('04-hardware-and-system.png')}"></div>
</div>""", "--pad:46px;--h1:46px;--logo:44px;--fb:17px;--ft:13px;--eb:15px")

# 8 ─ carousel, portrait 1080x1350 ──────────────────────────────────────────────
TRICKS = [
    ("01", "Signal blocking", "They block the remote.",
     "A cheap jammer drowns out the lock signal. The car stays open, and the code can be grabbed for later.",
     "Flags the blocking within seconds, and warns that cars may not be locked.", "block"),
    ("02", "Copy &amp; replay", "They copy a click and play it back.",
     "A recorded key-fob signal is re-sent later to open the car, sometimes right after a jam.",
     "Spots the repeat. Rolling codes should never be used twice.", "copy"),
    ("03", "Relay", "They reach a key through your wall.",
     "Relay gear stretches a stored key's signal out to a car on the lot, so the car thinks the key is right there.",
     "Alerts when a key in storage starts talking after hours.", "relay"),
    ("04", "Code scanning", "They guess, hundreds of times a minute.",
     "A handheld device fires off code after code, far faster than anyone presses a remote.",
     "Recognises the machine-speed pattern and raises the alarm.", "scan"),
]
post("08-carousel-1-cover", 1080, 1350, f"""
{glow(500, 700, 700, '#b3261e')}
<div class="frame" style="gap:40px;justify-content:center">
  {eyebrow()}
  <div class="big-num" style="margin-bottom:-30px">4</div>
  <h1>radio tricks used to steal cars from <span class="red">dealer lots.</span></h1>
  <p class="sub">No broken glass. No alarm. Just a signal. Here's how they work, and how FobGuard catches them.</p>
  <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px">
    {"".join(f'<div class="chip" style="border-radius:12px;padding:18px 20px;font-size:20px"><b>{t[0]}</b>&nbsp; {t[1]}</div>' for t in TRICKS)}
  </div>
  <div class="hud">Swipe <b>→</b></div>
  {footer(note=False)}
</div>""", "--pad:80px;--h1:92px;--sub:32px")
for i, (n, kind, title, body, catch, vk) in enumerate(TRICKS, start=2):
    post(f"08-carousel-{i}-{kind.split()[0].lower().replace('&amp;', 'and')}", 1080, 1350, f"""
{glow(620, 80, 520, '#b3261e')}
<div class="frame" style="gap:36px">
  <div style="display:flex;justify-content:space-between;align-items:center">{eyebrow(f"Trick {n} / 04")}<span class="hud">{kind}</span></div>
  <div class="big-num" style="font-size:230px;margin-bottom:-10px">{n}</div>
  <h1>{title}</h1>
  <p class="sub" style="max-width:34ch">{body}</p>
  <div style="border:1.5px solid var(--g700);border-radius:14px;padding:22px;background:rgba(22,24,21,.6)">{viz(vk)}</div>
  <div class="callout"><span>FOBGUARD</span>{catch}</div>
  {footer(note=False)}
</div>""", "--pad:80px;--h1:84px;--sub:32px")
post("08-carousel-6-cta", 1080, 1350, f"""
{glow(300, 600, 700, '#4e7a2a')}
<div class="frame" style="gap:34px">
  {eyebrow()}
  <h1>FobGuard hears <em>all four.</em></h1>
  <p class="sub">Passive radio sensors on your lot. Plain-English alerts on a screen in your office.</p>
  <div><div class="tv"><img src="{img('08-board-theft-alert.png')}"></div><div class="tv-stand"></div></div>
  <div style="display:flex;gap:20px;align-items:center;flex-wrap:wrap">
    <div class="cta">Request a briefing →</div><span class="hud">Receive-only · <b>Runs on-site</b></span></div>
  {footer()}
</div>""", "--pad:72px;--h1:96px;--sub:30px")


def main() -> int:
    missing = [p for p in ["01-dashboard-theft-alert.png", "04-hardware-and-system.png", "07-board-all-clear.png",
                           "08-board-theft-alert.png", "09-board-being-handled.png", "12-board-tablet-key-room.png",
                           "13-terminal-alerts.png"] if not (SCREENS / p).exists()]
    if missing:
        print("missing screenshots:", missing, file=sys.stderr)
        return 1
    BUILD.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    jobs = []
    for p in POSTS:
        f = BUILD / f"{p['name']}.html"
        f.write_text(p["html"])
        jobs.append({"html": f.as_uri(), "png": str(OUT / f"{p['name']}.png"), "w": p["w"], "h": p["h"]})
    js = BUILD / "render.js"
    js.write_text("""
const { chromium } = require('playwright');
(async () => {
  const jobs = JSON.parse(process.argv[2]);
  const b = await chromium.launch({args: ['--allow-file-access-from-files']});
  for (const j of jobs) {
    const pg = await b.newPage({viewport: {width: j.w, height: j.h}, deviceScaleFactor: 1});
    await pg.goto(j.html); await pg.evaluate(() => document.fonts.ready); await pg.waitForTimeout(400);
    const over = await pg.evaluate(() => [...document.querySelectorAll('.frame')].map(f => f.scrollHeight - f.clientHeight));
    await pg.screenshot({path: j.png});
    console.log(j.png.split('/').pop(), over.some(o => o > 1) ? 'OVERFLOW ' + over : 'ok');
    await pg.close();
  }
  await b.close();
})();
""")
    env = dict(os.environ, NODE_PATH=os.environ.get("NODE_PATH", "/opt/node22/lib/node_modules"))
    return subprocess.run(["node", str(js), json.dumps(jobs)], env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
