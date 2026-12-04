"""Shared glass design system + icon sprite for the FobGuard web pages.

Run `python3 -m anankos_fobguard.web._glass` after editing to re-inject the
blocks into dashboard.html and board.html (between the GLASS markers).
Kept in Python so the pages stay single, self-contained files.
"""

from __future__ import annotations

import re
from pathlib import Path

# Line-art glyphs (24x24, stroke). Rendered inside glass tiles with a gradient stroke.
GLYPHS = {
    "shield": '<path d="M12 2.8 4.5 5.6v5.9c0 4.6 3.1 8.7 7.5 9.9 4.4-1.2 7.5-5.3 7.5-9.9V5.6Z"/><path d="m8.8 12 2.2 2.2 4.4-4.6"/>',
    "radar": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="M12 12 18.4 5.6"/><circle cx="12" cy="12" r="1.2"/>',
    "bell": '<path d="M6.2 16.5V11a5.8 5.8 0 0 1 11.6 0v5.5l1.7 1.8H4.5Z"/><path d="M10 20.5a2.2 2.2 0 0 0 4 0"/>',
    "pin": '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11Z"/><circle cx="12" cy="10" r="2.4"/>',
    "chip": '<rect x="6" y="6" width="12" height="12" rx="2.5"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2.5V6M15 2.5V6M9 18v3.5M15 18v3.5M2.5 9H6M2.5 15H6M18 9h3.5M18 15h3.5"/>',
    "antenna": '<path d="M12 11v10"/><path d="M8.5 21h7"/><circle cx="12" cy="9" r="1.6"/><path d="M8.2 5.2a5.4 5.4 0 0 0 0 7.6M15.8 5.2a5.4 5.4 0 0 1 0 7.6"/><path d="M5.4 2.6a9.2 9.2 0 0 0 0 12.8M18.6 2.6a9.2 9.2 0 0 1 0 12.8"/>',
    "alert": '<path d="M10.3 3.9 2.2 18a2 2 0 0 0 1.7 3h16.2a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4.5"/><path d="M12 17.2h.01"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="m8.2 12.3 2.6 2.6 5-5.4"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c.6-3.3 3-5.2 6-5.2s5.4 1.9 6 5.2"/><path d="M15.5 5.2a3 3 0 0 1 0 5.6M17.5 14.9c1.9.6 3.2 2.3 3.5 5.1"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5.2"/><circle cx="12" cy="12" r="1.6"/><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3"/>',
    "doc": '<path d="M6.5 2.8h7.3l4.7 4.7v12.2a1.5 1.5 0 0 1-1.5 1.5h-10.5A1.5 1.5 0 0 1 5 19.7V4.3a1.5 1.5 0 0 1 1.5-1.5Z"/><path d="M13.5 2.8v5h5"/><path d="M8.5 13h7M8.5 16.5h5"/>',
    "wave": '<path d="M2 12h3l2.2-6 3.6 13 3.2-10 2.2 6H22"/>',
    "phone": '<path d="M5.2 3.5h3.3l1.6 4.2-2.1 1.4a11 11 0 0 0 6.9 6.9l1.4-2.1 4.2 1.6v3.3a2 2 0 0 1-2.2 2A16.8 16.8 0 0 1 3.2 5.7a2 2 0 0 1 2-2.2Z"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/><path d="M8 14h3v3H8z"/>',
    "key": '<circle cx="7.5" cy="15.5" r="4"/><path d="m10.4 12.6 9.1-9.1M16.5 6.5l2.6 2.6M14 9l2 2"/>',
    "heart": '<path d="M3 12h4l2-4 4 9 2-5h6"/>',
    "volume": '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4Z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/><circle cx="12" cy="15.5" r="1.3"/>',
    "question": '<circle cx="12" cy="12" r="9"/><path d="M9.2 9.3a2.9 2.9 0 0 1 5.6 1c0 2-2.8 2.6-2.8 4.2"/><path d="M12 17.6h.01"/>',
    "tool": '<path d="M14.6 6.3a4 4 0 0 0 5.1 5.1L13 18.1l-3-3 6.7-6.7Z"/><path d="m10 15.1-5.4 5.4a1.9 1.9 0 0 1-2.7-2.7L7.3 12.4"/>',
}

SPRITE = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>'
          '<linearGradient id="gstroke" x1="0" y1="0" x2="0" y2="1">'
          '<stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#ffffff" stop-opacity=".72"/></linearGradient>'
          + "".join(f'<symbol id="i-{k}" viewBox="0 0 24 24" fill="none" stroke="url(#gstroke)" stroke-width="1.7" '
                    f'stroke-linecap="round" stroke-linejoin="round">{v}</symbol>' for k, v in GLYPHS.items())
          + "</defs></svg>")

# Glass icon tile: hued glass with a specular highlight, inner rim light and soft glow.
ICON_CSS = """
.gicon{--hue:143,191,90;position:relative;display:inline-grid;place-items:center;flex:none;
  width:var(--gs,36px);height:var(--gs,36px);border-radius:calc(var(--gs,36px) * .3);
  background:
    radial-gradient(120% 90% at 30% 0%,rgba(255,255,255,.55),rgba(255,255,255,0) 52%),
    linear-gradient(155deg,rgba(var(--hue),.95),rgba(var(--hue),.42) 58%,rgba(var(--hue),.7));
  box-shadow:inset 0 1px 0 rgba(255,255,255,.55),inset 0 -1px 0 rgba(0,0,0,.25),inset 0 0 0 1px rgba(255,255,255,.18),
    0 6px 18px rgba(var(--hue),.35),0 2px 6px rgba(0,0,0,.35)}
.gicon::after{content:"";position:absolute;inset:1px;border-radius:inherit;pointer-events:none;
  background:linear-gradient(180deg,rgba(255,255,255,.28),rgba(255,255,255,0) 46%)}
.gicon svg{width:58%;height:58%;position:relative;z-index:1;filter:drop-shadow(0 1px 1px rgba(0,0,0,.35))}
.gicon.lg{--gs:52px} .gicon.sm{--gs:28px} .gicon.xs{--gs:22px}
.h-green{--hue:120,196,98} .h-teal{--hue:52,190,170} .h-blue{--hue:86,132,255} .h-violet{--hue:140,104,255}
.h-amber{--hue:245,170,60} .h-red{--hue:240,82,72} .h-gold{--hue:236,196,72} .h-slate{--hue:120,130,140}
.h-rose{--hue:236,96,140}
"""


def icon(name: str, hue: str = "green", size: str = "") -> str:
    return f'<span class="gicon h-{hue} {size}"><svg><use href="#i-{name}"/></svg></span>'


def inject(path: Path, block: str, marker: str) -> None:
    s = path.read_text(encoding="utf-8")
    start, end = f"<!--GLASS:{marker}-->", f"<!--/GLASS:{marker}-->"
    new = f"{start}{block}{end}"
    if start in s:
        s = re.sub(re.escape(start) + ".*?" + re.escape(end), lambda m: new, s, flags=re.S)
    else:
        raise SystemExit(f"marker {start} missing in {path.name}")
    path.write_text(s, encoding="utf-8")


if __name__ == "__main__":
    here = Path(__file__).parent
    for page in ("dashboard.html", "board.html"):
        inject(here / page, SPRITE, "sprite")
        inject(here / page, f"<style>{ICON_CSS}</style>", "iconcss")
    print("injected glass sprite + icon css")
