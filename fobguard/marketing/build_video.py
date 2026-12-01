"""Render the FobGuard teaser video (vertical 9:16 and square 1:1).

    python3 marketing/build_video.py            # both formats
    python3 marketing/build_video.py vertical   # just one

How it works: an HTML composition with a deterministic timeline
(`render(t)`), screenshotted frame by frame with Playwright and encoded
with ffmpeg. The soundtrack is synthesised here with NumPy (original,
royalty-free). Product imagery comes from marketing/screens and
marketing/social; the end card notes that demo data is simulated.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "video"
BUILD = HERE / ".build"
FPS = 30
TOTAL = 34.0

FORMATS = {"vertical": (1080, 1920), "square": (1080, 1080)}


def uri(rel: str) -> str:
    return (HERE / rel).as_uri()


# --------------------------------------------------------------------------
# Composition
# --------------------------------------------------------------------------

HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{--ink:#0b0c0a;--white:#f5f4ef;--g300:#b3b5ae;--g400:#8a8d86;--green:#8fbf5a;--olive:#4e5540;--red:#ff6f61;--W:__W__px;--H:__H__px;
  --sans:"Inter",system-ui,sans-serif;--mono:"JetBrains Mono",monospace}
*{box-sizing:border-box;margin:0}
html,body{width:var(--W);height:var(--H);overflow:hidden;background:var(--ink);color:var(--white);font-family:var(--sans)}
#bgred,#bggreen{position:absolute;inset:0;opacity:0}
#bgred{background:radial-gradient(ellipse at 50% 55%,#5c0f0b 0%,#2a0705 45%,var(--ink) 80%)}
#bggreen{background:radial-gradient(ellipse at 50% 55%,#1f3313 0%,#0f170a 45%,var(--ink) 80%)}
#grid{position:absolute;inset:0;background-image:linear-gradient(rgba(143,191,90,.07) 1px,transparent 1px),linear-gradient(90deg,rgba(143,191,90,.07) 1px,transparent 1px);
  background-size:54px 54px;mask-image:radial-gradient(ellipse at 50% 45%,#000 25%,transparent 80%)}
.scene{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;opacity:0;padding:0 70px;text-align:center}
.hud{font:500 30px/1.3 var(--mono);letter-spacing:.24em;color:var(--green);text-transform:uppercase}
.hud.dim{color:var(--g400)}
h1{font-weight:800;letter-spacing:-.035em;line-height:1;font-size:var(--h1)}
h1 .red{color:var(--red)} h1 .green{color:var(--green)}
.word{display:inline-block;opacity:0;transform:translateY(40px)}
.sub{font-size:var(--sub);color:var(--g300);line-height:1.35;max-width:22ch}
canvas{display:block}
.tv{background:#050605;border-radius:22px;padding:16px;box-shadow:0 0 0 2px #2a2d28,0 50px 120px rgba(0,0,0,.7);position:relative}
.tv img{display:block;width:100%;border-radius:8px}
.tv .layer{position:absolute;left:16px;top:16px;right:16px;bottom:16px;border-radius:8px;overflow:hidden}
.tv .layer img{width:100%;height:100%}
.ripple{position:absolute;border-radius:50%;border:5px solid #fff;width:40px;height:40px;margin:-20px 0 0 -20px;opacity:0}
.slide{position:absolute;box-shadow:0 40px 100px rgba(0,0,0,.6);border-radius:18px;overflow:hidden}
.slide img{display:block;width:100%}
.feed{overflow:hidden;position:relative;border-radius:16px;box-shadow:0 0 0 2px #2e312c;background:#161815}
.feed img{position:absolute;max-width:none}
.feedbar{height:46px;background:#1f221e;border-bottom:1px solid #2e312c;display:flex;align-items:center;gap:10px;padding:0 18px;font:500 18px var(--mono);color:var(--g400);letter-spacing:.12em}
.feedbar i{width:12px;height:12px;border-radius:50%;background:#3a3d37}
.arrow{font:300 90px/1 var(--sans);color:var(--green)}
.logo{width:var(--logo);height:var(--logo);border-radius:50%;box-shadow:0 0 80px rgba(143,191,90,.25)}
.brand{font:600 var(--brand)/1 var(--mono);letter-spacing:.34em}
.brand b{color:var(--green);font-weight:600}
.chip{font:500 24px/1 var(--mono);letter-spacing:.12em;padding:16px 22px;border:2px solid var(--olive);border-radius:999px;color:var(--white)}
.cta{background:var(--green);color:#0b0c0a;font-weight:800;font-size:40px;padding:24px 40px;border-radius:16px}
#note{position:absolute;left:0;right:0;bottom:var(--notepos);text-align:center;font:400 20px var(--mono);color:var(--g400);letter-spacing:.1em;opacity:0}
#flash{position:absolute;inset:0;background:#ff3b2f;opacity:0;mix-blend-mode:screen}
#vignette{position:absolute;inset:0;box-shadow:inset 0 0 var(--vig) rgba(0,0,0,.85);pointer-events:none}
</style></head>
<body>
<div id="bgred"></div><div id="bggreen"></div><div id="grid"></div>

<!-- S1: quiet night -->
<div class="scene" id="s1" style="gap:46px">
  <div class="hud" id="clock"></div>
  <canvas id="wave1" width="__W__" height="300"></canvas>
  <div class="sub" id="s1sub" style="font-size:var(--sub)">Everything looks quiet.</div>
</div>

<!-- S2: hook -->
<div class="scene" id="s2" style="gap:50px">
  <h1 id="hook1"></h1>
  <canvas id="wave2" width="__W__" height="260"></canvas>
  <h1 id="hook2" class="red-line"></h1>
</div>

<!-- S3: four tricks -->
<div class="scene" id="s3" style="justify-content:flex-start;padding-top:var(--s3top)">
  <div class="hud" id="trickhud">4 radio tricks. No keys needed.</div>
  <div id="slides" style="position:relative;width:var(--slideW);height:var(--slideH);margin-top:40px">
    __SLIDES__
  </div>
</div>

<!-- S4: FobGuard hears it -->
<div class="scene" id="s4" style="gap:60px">
  <h1 id="hears"><span class="word">FobGuard</span> <span class="word">hears</span> <span class="word red" style="color:var(--red)">it.</span></h1>
  <div class="tv" id="tv4" style="width:var(--tvW)"><img src="__BOARD_ALERT__"></div>
</div>

<!-- S5: noise in, English out -->
<div class="scene" id="s5" style="gap:28px">
  <div class="hud dim">What the radio hears</div>
  <div class="feed" id="feed" style="width:var(--feedW);height:var(--feedH)">
    <div class="feedbar"><i></i><i></i><i></i><span style="margin-left:8px">LIVE RF ACTIVITY</span></div>
    <img id="feedimg" src="__DASH__">
  </div>
  <div class="arrow" id="arrow5">↓</div>
  <h1 id="plain" style="font-size:var(--h1s)"><span class="green">Plain English</span> out.</h1>
  <div class="tv" style="width:var(--tvW5)"><img src="__BOARD_ALERT__"></div>
</div>

<!-- S6: I'm on it -->
<div class="scene" id="s6" style="gap:60px">
  <h1 style="font-size:var(--h1s)">Every alert comes<br>with <span class="green">a plan.</span></h1>
  <div class="tv" id="tv6" style="width:var(--tvW)">
    <img src="__BOARD_ALERT__">
    <div class="layer" id="handled" style="opacity:0"><img src="__BOARD_HANDLED__"></div>
    <div class="ripple" id="ripple"></div>
  </div>
  <div class="hud" id="onit" style="opacity:0">“I'm on it.”</div>
</div>

<!-- S7: green means go home -->
<div class="scene" id="s7" style="gap:60px">
  <h1><span class="green">Green</span> means<br>go home.</h1>
  <div class="tv" style="width:var(--tvW)"><img src="__BOARD_CLEAR__"></div>
</div>

<!-- S8: end card -->
<div class="scene" id="s8" style="gap:40px">
  <img class="logo" id="logo" src="__LOGO__">
  <div class="brand" id="brand">ANANKOS <b>FOBGUARD</b></div>
  <div class="sub" id="tag" style="max-width:20ch">Passive RF theft detection for dealerships.</div>
  <div style="display:flex;gap:16px;flex-wrap:wrap;justify-content:center" id="chips">
    <span class="chip">Receive-only</span><span class="chip">Runs on-site</span><span class="chip">Plain-English alerts</span></div>
  <div class="cta" id="cta">Request a briefing →</div>
</div>

<div id="flash"></div><div id="vignette"></div>
<div id="note">Simulated demo data shown</div>

<script>
const W = __W__, H = __H__;
const $ = id => document.getElementById(id);
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const seg = (t, a, b) => clamp((t - a) / (b - a));
const ease = x => x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
const out = x => 1 - Math.pow(1 - x, 3);
// [id, start, end] with 0.45s fades
const SCENES = [["s1", 0, 3.6], ["s2", 3.4, 7.6], ["s3", 7.4, 13.6], ["s4", 13.4, 18.1], ["s5", 17.9, 22.2],
                ["s6", 22.0, 26.2], ["s7", 26.0, 29.7], ["s8", 29.5, 34.1]];

function rnd(seed){ let s = seed * 9301 + 49297; return () => ((s = (s * 9301 + 49297) % 233280) / 233280); }

// a key-fob style pulse train scrolling across, optionally swamped by a jammer
function drawWave(cv, t, jam, color){
  const c = cv.getContext("2d"), w = cv.width, h = cv.height, mid = h / 2;
  c.clearRect(0, 0, w, h);
  c.strokeStyle = "rgba(143,191,90,.18)"; c.lineWidth = 2; c.beginPath(); c.moveTo(0, mid); c.lineTo(w, mid); c.stroke();
  const bits = [1,0,1,1,0,0,1,0,1,1,1,0,0,1,0,1,0,0,1,1,0,1,0,1,1,0,1,0,0,1,1,0];
  const unit = 13, period = bits.length * unit * 3 + 260;
  const off = (t * 230) % period;
  c.fillStyle = color;
  for (let rep = -1; rep < 3; rep++){
    let x = rep * period - off + 120;
    for (const b of bits){
      const on = b ? unit : unit * 2, offd = b ? unit * 2 : unit;
      const env = 1 - Math.min(1, Math.abs((x - w / 2) / (w * .62))) ** 2;
      if (x > -40 && x < w + 40) c.fillRect(x, mid - 70 * env, on, 140 * env);
      x += on + offd;
    }
  }
  if (jam > 0){
    const r = rnd(Math.floor(t * 30) + 1);
    c.strokeStyle = `rgba(255,111,97,${.25 + .7 * jam})`; c.lineWidth = 4; c.beginPath();
    for (let x = 0; x <= w; x += 8){ const y = mid + (r() - .5) * h * .95 * jam; x ? c.lineTo(x, y) : c.moveTo(x, y); }
    c.stroke();
  }
}

function words(el, text, t, start, step, cls){
  if (!el.dataset.built){ el.innerHTML = text.split(" ").map(w => `<span class="word ${cls || ""}">${w}</span>`).join(" "); el.dataset.built = 1; }
  [...el.children].forEach((s, i) => { const p = out(seg(t, start + i * step, start + i * step + .35));
    s.style.opacity = p; s.style.transform = `translateY(${(1 - p) * 40}px)`; });
}

function render(t){
  for (const [id, a, b] of SCENES){
    const o = Math.min(seg(t, a, a + .45), 1 - seg(t, b - .45, b));
    $(id).style.opacity = o; $(id).style.visibility = o > 0 ? "visible" : "hidden";
  }
  // backgrounds
  $("bgred").style.opacity = Math.max(seg(t, 5.2, 6.5) * (1 - seg(t, 7.4, 8.4)) * .7, seg(t, 13.5, 14.1) * (1 - seg(t, 25.6, 26.6)));
  $("bggreen").style.opacity = seg(t, 26.0, 27.0) * (1 - seg(t, 29.4, 30.4));
  const flash = t > 13.9 && t < 14.6 ? (1 - seg(t, 13.9, 14.6)) * .55 : 0;
  $("flash").style.opacity = flash;
  $("note").style.opacity = (seg(t, 13.6, 14.2) * (1 - seg(t, 29.3, 29.8))) * .9 + seg(t, 30.5, 31.2) * .9;

  // S1
  const clock = "02:13 AM · BACK LOT · CLOSED";
  $("clock").textContent = clock.slice(0, Math.floor(seg(t, .2, 1.6) * clock.length)) + (t % 1 < .5 ? "▌" : " ");
  drawWave($("wave1"), t, 0, "#8fbf5a");
  $("s1sub").style.opacity = seg(t, 1.6, 2.2);

  // S2
  words($("hook1"), "Thieves don't need your keys.", t, 3.6, .14);
  words($("hook2"), "They need your signal.", t, 5.3, .16, "red");
  [...$("hook2").children].forEach(s => s.style.color = "var(--red)");
  drawWave($("wave2"), t, seg(t, 5.2, 6.4), t < 5.6 ? "#8fbf5a" : "#4e5540");

  // S3: four slides, 1.45s each, sliding in from the right
  const st = [8.0, 9.45, 10.9, 12.35];
  document.querySelectorAll(".slide").forEach((el, i) => {
    const pin = out(seg(t, st[i], st[i] + .45)), pout = ease(seg(t, st[i] + 1.3, st[i] + 1.75));
    const x = (1 - pin) * W * .9 - pout * W * .9;
    const z = 1 + .04 * seg(t, st[i], st[i] + 1.75);
    el.style.transform = `translateX(${x}px) scale(${z}) rotate(${(1 - pin) * 4 - pout * 4}deg)`;
    el.style.opacity = i === 3 ? pin : pin * (1 - pout * .9);
  });
  $("trickhud").style.opacity = seg(t, 7.6, 8.1);

  // S4
  words($("hears"), "FobGuard hears it.", t, 13.7, .18);
  const hw = $("hears").children; if (hw[2]) hw[2].style.color = "var(--red)";
  const tvIn = out(seg(t, 13.9, 14.6));
  $("tv4").style.transform = `translateY(${(1 - tvIn) * 260}px) scale(${.92 + .08 * tvIn + .03 * seg(t, 14.6, 18)})`;
  $("tv4").style.boxShadow = `0 0 0 2px #2a2d28, 0 0 ${60 + 60 * Math.abs(Math.sin(t * 4))}px rgba(255,59,47,${.35 * tvIn})`;

  // S5: scroll the raw feed
  const fs = $("feedimg"), k = __FEEDK__;
  fs.style.width = (1280 * k) + "px";
  fs.style.left = (-853 * k) + "px";
  fs.style.top = (46 - 566 * k - 120 * seg(t, 18, 22)) + "px";
  $("arrow5").style.transform = `translateY(${Math.sin(t * 6) * 8}px)`;

  // S6: tap "I'm on it" then show who is handling it
  const tv6 = $("tv6"), rp = $("ripple");
  const tap = 23.4, img = tv6.querySelector("img");
  const bx = 16 + img.clientWidth * (1503 / 1920), by = 16 + img.clientHeight * (690 / 1080);
  rp.style.left = bx + "px"; rp.style.top = by + "px";
  const rpp = seg(t, tap, tap + .6);
  rp.style.opacity = rpp > 0 && rpp < 1 ? 1 - rpp : 0; rp.style.transform = `scale(${1 + rpp * 3})`;
  $("handled").style.opacity = seg(t, tap + .25, tap + .6);
  $("onit").style.opacity = seg(t, tap + .3, tap + .8);

  // S8
  const lg = out(seg(t, 29.7, 30.5));
  $("logo").style.transform = `scale(${.6 + .4 * lg}) rotate(${(1 - lg) * -12}deg)`; $("logo").style.opacity = lg;
  $("brand").style.opacity = seg(t, 30.1, 30.7); $("brand").style.letterSpacing = (.6 - .26 * out(seg(t, 30.1, 31))) + "em";
  $("tag").style.opacity = seg(t, 30.6, 31.2);
  $("chips").style.opacity = seg(t, 31.0, 31.6);
  const ct = out(seg(t, 31.4, 32.0)); $("cta").style.opacity = ct; $("cta").style.transform = `translateY(${(1 - ct) * 30}px)`;
}
window.render = render;
</script></body></html>"""

LAYOUT = {
    "vertical": {"--h1": "118px", "--h1s": "92px", "--sub": "40px", "--tvW": "960px", "--tvW5": "760px",
                 "--feedW": "900px", "--feedH": "520px", "--slideW": "940px", "--slideH": "1175px",
                 "--s3top": "200px", "--logo": "260px", "--brand": "44px", "--notepos": "150px", "--vig": "260px",
                 "feedk": 900 / 406},
    "square": {"--h1": "96px", "--h1s": "68px", "--sub": "36px", "--tvW": "820px", "--tvW5": "520px",
               "--feedW": "760px", "--feedH": "300px", "--slideW": "690px", "--slideH": "862px",
               "--s3top": "40px", "--logo": "190px", "--brand": "40px", "--notepos": "36px", "--vig": "200px",
               "feedk": 760 / 406},
}


def composition(fmt: str) -> str:
    w, h = FORMATS[fmt]
    lay = LAYOUT[fmt]
    slides = "\n".join(
        f'<div class="slide" style="width:100%;opacity:0"><img src="{uri("social/" + n)}"></div>'
        for n in ("08-carousel-2-signal.png", "08-carousel-3-copy.png", "08-carousel-4-relay.png", "08-carousel-5-code.png"))
    html = (HTML.replace("__W__", str(w)).replace("__H__", str(h)).replace("__SLIDES__", slides)
            .replace("__BOARD_ALERT__", uri("screens/08-board-theft-alert.png"))
            .replace("__BOARD_HANDLED__", uri("screens/09-board-being-handled.png"))
            .replace("__BOARD_CLEAR__", uri("screens/07-board-all-clear.png"))
            .replace("__DASH__", uri("screens/01-dashboard-theft-alert.png"))
            .replace("__LOGO__", uri("assets/anankos-logo-1.png"))
            .replace("__FEEDK__", f"{lay['feedk']:.4f}"))
    css = ";".join(f"{k}:{v}" for k, v in lay.items() if k.startswith("--"))
    return html.replace("</style>", f":root{{{css}}}</style>", 1)


# --------------------------------------------------------------------------
# Soundtrack (synthesised, royalty-free)
# --------------------------------------------------------------------------

def soundtrack(path: Path, sr: int = 48000) -> None:
    n = int(TOTAL * sr)
    t = np.arange(n) / sr
    L = np.zeros(n)
    R = np.zeros(n)

    def env(a, b, fade=0.8):
        e = np.clip((t - a) / fade, 0, 1) * np.clip((b - t) / fade, 0, 1)
        return e

    def add(sig, start, gain=1.0, pan=0.0):
        i = int(start * sr)
        j = min(n, i + sig.size)
        if j <= i:
            return
        L[i:j] += sig[: j - i] * gain * (1 - pan) / 1
        R[i:j] += sig[: j - i] * gain * (1 + pan) / 1

    # dark drone through the threat section, opening up at the end
    lfo = 0.6 + 0.4 * np.sin(2 * np.pi * 0.11 * t)
    drone = (np.sin(2 * np.pi * 55 * t) + .55 * np.sin(2 * np.pi * 82.4 * t + 1) + .3 * np.sin(2 * np.pi * 110.3 * t)) * lfo
    L += .16 * drone * env(0, 26.4, 2.0)
    R += .16 * drone * env(0, 26.4, 2.0)

    # radar-style ticks (quiet lot) for the first scenes
    for k, st in enumerate(np.arange(0.4, 13.4, 0.5)):
        d = np.arange(int(.05 * sr)) / sr
        tick = np.sin(2 * np.pi * 1800 * d) * np.exp(-d * 90)
        add(tick, st, .10 if st < 5.2 else .06, pan=-.3 if k % 2 else .3)

    # jammer: band-limited noise swell
    rng = np.random.default_rng(3)
    noise = rng.standard_normal(n)
    noise = np.convolve(noise, np.ones(12) / 12, mode="same")
    jam = noise * env(5.2, 7.7, .9) * 0.35
    L += jam
    R += np.roll(jam, 97)

    # impacts on scene changes / trick slides
    def boom(start, gain=.9):
        d = np.arange(int(.6 * sr)) / sr
        f = 40 + 90 * np.exp(-d * 18)
        sig = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-d * 6)
        add(sig, start, gain)
    for s in (3.55, 8.0, 9.45, 10.9, 12.35, 13.9, 22.0, 29.7):
        boom(s, 1.0 if s in (13.9, 29.7) else .7)

    # whooshes for slide transitions
    for s in (7.9, 9.35, 10.8, 12.25):
        d = np.arange(int(.45 * sr)) / sr
        wn = rng.standard_normal(d.size) * np.sin(np.pi * d / d[-1]) ** 2
        add(np.convolve(wn, np.ones(30) / 30, mode="same"), s, .5, pan=.4)

    # alarm chime (same pattern as the status board), twice
    for rep in (14.05, 15.35):
        for k in range(3):
            d = np.arange(int(.22 * sr)) / sr
            b = np.sign(np.sin(2 * np.pi * 880 * d)) * .5 + .5 * np.sin(2 * np.pi * 880 * d)
            add(b * np.exp(-d * 4) * np.clip(d / .005, 0, 1), rep + k * .35, .22)

    # tap at "I'm on it"
    d = np.arange(int(.08 * sr)) / sr
    add(np.sin(2 * np.pi * 1200 * d) * np.exp(-d * 60), 23.4, .4)

    # resolve: A-major pad for "green means go home" and the end card
    pad = sum(np.sin(2 * np.pi * f * t + i) for i, f in enumerate((220.0, 277.18, 329.63, 440.0)))
    pad *= (0.8 + 0.2 * np.sin(2 * np.pi * 0.25 * t))
    L += .07 * pad * env(25.9, TOTAL, 1.6)
    R += .07 * pad * env(25.9, TOTAL, 1.6)

    # gentle fade at the very end, normalise to -1 dBFS
    fade = np.clip((TOTAL - t) / 1.2, 0, 1)
    L *= fade
    R *= fade
    peak = max(np.abs(L).max(), np.abs(R).max())
    gain = (10 ** (-1 / 20)) / peak
    stereo = (np.stack([L, R], axis=1) * gain * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

RENDER_JS = r"""
const { chromium } = require('playwright');
const { spawn } = require('child_process');
(async () => {
  const [html, out, w, h, fps, total] = process.argv.slice(2);
  const b = await chromium.launch({args: ['--allow-file-access-from-files']});
  const pg = await b.newPage({viewport: {width: +w, height: +h}, deviceScaleFactor: 1});
  await pg.goto(html); await pg.evaluate(() => document.fonts.ready);
  await pg.evaluate(() => Promise.all([...document.images].map(i => i.complete ? 0 : new Promise(r => i.onload = r))));
  const ff = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', fps, '-c:v', 'mjpeg', '-i', '-',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', fps, out], {stdio: ['pipe', 'inherit', 'inherit']});
  const n = Math.round(+fps * +total);
  for (let i = 0; i < n; i++) {
    await pg.evaluate(t => window.render(t), i / +fps);
    const buf = await pg.screenshot({type: 'jpeg', quality: 93});
    if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
    if (i % 150 === 0) console.log(`  frame ${i}/${n}`);
  }
  ff.stdin.end();
  await new Promise(r => ff.on('close', r));
  await b.close();
})();
"""


def build(fmt: str, audio: Path) -> Path:
    w, h = FORMATS[fmt]
    BUILD.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    html = BUILD / f"video-{fmt}.html"
    html.write_text(composition(fmt))
    js = BUILD / "render_video.js"
    js.write_text(RENDER_JS)
    silent = BUILD / f"video-{fmt}-silent.mp4"
    env = dict(os.environ, NODE_PATH=os.environ.get("NODE_PATH", "/opt/node22/lib/node_modules"))
    print(f"rendering {fmt} {w}x{h} ...", flush=True)
    subprocess.run(["node", str(js), html.as_uri(), str(silent), str(w), str(h), str(FPS), str(TOTAL)],
                   env=env, check=True)
    final = OUT / f"fobguard-teaser-{fmt}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(audio), "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(final)], check=True)
    return final


def main(argv: list[str]) -> int:
    fmts = argv or list(FORMATS)
    BUILD.mkdir(exist_ok=True)
    audio = BUILD / "soundtrack.wav"
    soundtrack(audio)
    for f in fmts:
        print("wrote", build(f, audio))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
