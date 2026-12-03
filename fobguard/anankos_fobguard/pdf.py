"""Tiny dependency-free PDF writer (text, lines, boxes, tables).

Uses the PDF standard fonts (Helvetica, Helvetica-Bold, Courier) with
WinAnsi encoding, so nothing has to be embedded and it works the same on
Linux and Windows. Enough for clean, printable evidence reports.
"""

from __future__ import annotations

import time
import zlib

# Glyph widths (1/1000 em) for ASCII 32..126 from the Adobe AFM files.
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
         556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
         500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469,
         556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
         278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_HELVB = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
          556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278,
          556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584,
          556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556,
          333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
FONTS = {"F1": ("Helvetica", _HELV), "F2": ("Helvetica-Bold", _HELVB), "F3": ("Courier", None)}
REG, BOLD, MONO = "F1", "F2", "F3"

LETTER = (612.0, 792.0)


def _w(ch: str, font: str) -> int:
    table = FONTS[font][1]
    if table is None:
        return 600
    o = ord(ch)
    return table[o - 32] if 32 <= o <= 126 else 556


def text_width(s: str, font: str, size: float) -> float:
    return sum(_w(c, font) for c in s) * size / 1000.0


def _enc(s: str) -> bytes:
    b = s.encode("cp1252", errors="replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"").replace(b"\n", b" ")


def wrap(s: str, font: str, size: float, width: float) -> list[str]:
    out: list[str] = []
    for para in str(s).split("\n"):
        words = para.split(" ")
        line = ""
        for w in words:
            cand = w if not line else line + " " + w
            if text_width(cand, font, size) <= width:
                line = cand
                continue
            if line:
                out.append(line)
            # hard-break very long tokens (hashes, URLs)
            while text_width(w, font, size) > width:
                n = max(1, int(len(w) * width / max(text_width(w, font, size), 1)))
                while n > 1 and text_width(w[:n], font, size) > width:
                    n -= 1
                out.append(w[:n])
                w = w[n:]
            line = w
        out.append(line)
    return out


class Doc:
    def __init__(self, title: str = "", author: str = "", margins: float = 54, size=LETTER):
        self.title, self.author = title, author
        self.W, self.H = size
        self.m = margins
        self.pages: list[list[bytes]] = []
        self.y = 0.0
        self.header = None   # callable(doc) drawn at the top of every page
        self.footer = None   # callable(doc, page_no, total)
        self.new_page()

    # -- primitives ---------------------------------------------------------------
    @property
    def ops(self) -> list[bytes]:
        return self.pages[-1]

    def new_page(self) -> None:
        self.pages.append([])
        self.y = self.H - self.m
        if self.header:
            self.header(self)

    def color(self, rgb, stroke=False) -> None:
        r, g, b = rgb
        self.ops.append(f"{r:.3f} {g:.3f} {b:.3f} {'RG' if stroke else 'rg'}\n".encode())

    def text(self, x: float, y: float, s: str, font: str = REG, size: float = 10, rgb=(0, 0, 0)) -> None:
        self.color(rgb)
        self.ops.append(f"BT /{font} {size:.2f} Tf {x:.2f} {y:.2f} Td (".encode() + _enc(s) + b") Tj ET\n")

    def line(self, x1, y1, x2, y2, width=0.6, rgb=(0.6, 0.6, 0.6)) -> None:
        self.color(rgb, stroke=True)
        self.ops.append(f"{width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S\n".encode())

    def rect(self, x, y, w, h, fill=None, stroke=None, width=0.6) -> None:
        if fill:
            self.color(fill)
        if stroke:
            self.color(stroke, stroke=True)
        op = "B" if fill and stroke else ("f" if fill else "S")
        self.ops.append(f"{width:.2f} w {x:.2f} {y:.2f} {w:.2f} {h:.2f} re {op}\n".encode())

    # -- flow layout ------------------------------------------------------------------
    @property
    def width(self) -> float:
        return self.W - 2 * self.m

    def space(self, h: float) -> None:
        if self.y - h < self.m + 30:
            self.new_page()

    def gap(self, h: float = 8) -> None:
        self.y -= h

    def para(self, s: str, font: str = REG, size: float = 10, rgb=(0, 0, 0), lead: float = 1.35,
             x: float | None = None, width: float | None = None) -> None:
        x = self.m if x is None else x
        width = self.width if width is None else width
        for ln in wrap(s, font, size, width):
            self.space(size * lead)
            self.y -= size * lead
            self.text(x, self.y + size * 0.25, ln, font, size, rgb)

    def heading(self, s: str, size: float = 13, rgb=(0.1, 0.1, 0.1), rule=(0.31, 0.33, 0.25)) -> None:
        self.space(size * 3)
        self.gap(size * 0.9)
        self.y -= size
        self.text(self.m, self.y, s, BOLD, size, rgb)
        self.y -= 5
        self.line(self.m, self.y, self.W - self.m, self.y, 1.2, rule)
        self.y -= 6

    def table(self, cols: list[tuple[str, float]], rows: list[list[str]], size: float = 8.5,
              font: str = REG, head_font: str = BOLD, zebra=(0.955, 0.955, 0.945), pad: float = 3.5,
              mono_cols: set[int] | None = None, grid: bool = False, min_row_h: float = 0) -> None:
        """cols: (title, width fraction). Cells wrap; header repeats on new pages."""
        mono_cols = mono_cols or set()
        widths = [f * self.width for _, f in cols]
        lead = size * 1.3

        def vlines(top, h):
            if not grid:
                return
            x = self.m
            for w in widths:
                self.rect(x, top - h, w, h, stroke=(0.45, 0.45, 0.42), width=0.5)
                x += w

        def header():
            heads = [wrap(title, head_font, size, w - 2 * pad) for (title, _), w in zip(cols, widths)]
            h = max(len(x) for x in heads) * lead + 2 * pad
            self.space(h + lead)
            self.rect(self.m, self.y - h, self.width, h, fill=(0.88, 0.89, 0.85))
            x = self.m
            for lines, w in zip(heads, widths):
                for k, ln in enumerate(lines):
                    self.text(x + pad, self.y - pad - size - k * lead + 1, ln, head_font, size)
                x += w
            vlines(self.y, h)
            self.y -= h

        header()
        for i, row in enumerate(rows):
            cells = [wrap(str(c), MONO if j in mono_cols else font, size, w - 2 * pad)
                     for j, (c, w) in enumerate(zip(row, widths))]
            h = max(max(len(c) for c in cells) * lead + 2 * pad, min_row_h)
            if self.y - h < self.m + 30:
                self.new_page()
                header()
            if zebra and i % 2:
                self.rect(self.m, self.y - h, self.width, h, fill=zebra)
            x = self.m
            for j, (lines, w) in enumerate(zip(cells, widths)):
                for k, ln in enumerate(lines):
                    self.text(x + pad, self.y - pad - size - k * lead + 1, ln,
                              MONO if j in mono_cols else font, size)
                x += w
            vlines(self.y, h)
            self.y -= h
        self.line(self.m, self.y, self.W - self.m, self.y, 0.5)

    def kv(self, items: list[tuple[str, str]], key_w: float = 0.28, size: float = 10) -> None:
        kw = self.width * key_w
        for k, v in items:
            lines = wrap(str(v), REG, size, self.width - kw)
            h = len(lines) * size * 1.4
            self.space(h + 2)
            self.text(self.m, self.y - size, k, BOLD, size, (0.25, 0.25, 0.25))
            for i, ln in enumerate(lines):
                self.text(self.m + kw, self.y - size - i * size * 1.4, ln, REG, size)
            self.y -= h + 3

    # -- output -------------------------------------------------------------------------
    def render(self) -> bytes:
        total = len(self.pages)
        if self.footer:
            for i in range(total):
                saved = self.pages
                self.pages = [self.pages[i]]
                self.footer(self, i + 1, total)
                self.pages = saved
        objs: list[bytes] = []

        def add(b: bytes) -> int:
            objs.append(b)
            return len(objs)

        font_ids = {}
        for key, (name, _) in FONTS.items():
            font_ids[key] = add(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode())
        fonts = " ".join(f"/{k} {v} 0 R" for k, v in font_ids.items())
        pages_id = len(objs) + 1 + 2 * total + 1  # placeholder computed below
        page_ids = []
        content_ids = []
        for ops in self.pages:
            raw = b"".join(ops)
            comp = zlib.compress(raw, 9)
            content_ids.append(add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(comp) + comp + b"\nendstream"))
            page_ids.append(add(b""))  # filled after we know the Pages id
        pages_id = add(b"")
        for pid, cid in zip(page_ids, content_ids):
            objs[pid - 1] = (f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {self.W:.0f} {self.H:.0f}] "
                             f"/Resources << /Font << {fonts} >> >> /Contents {cid} 0 R >>").encode()
        objs[pages_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {total} >>").encode()
        catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
        stamp = time.strftime("D:%Y%m%d%H%M%SZ", time.gmtime())
        info = add(b"<< /Title (" + _enc(self.title) + b") /Author (" + _enc(self.author) +
                   b") /Producer (Anankos FobGuard) /CreationDate (" + stamp.encode() + b") >>")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, start=1):
            offsets.append(len(out))
            out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode()
        out += (f"trailer\n<< /Size {len(objs) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
                f"startxref\n{xref}\n%%EOF\n").encode()
        return bytes(out)
