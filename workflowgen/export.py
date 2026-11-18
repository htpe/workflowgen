"""Write a Scene to PNG (Pillow) or to vector EPS / SVG / PDF (written by hand, no extra tools needed)."""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from xml.sax.saxutils import escape

from PIL import Image, ImageColor, ImageDraw, ImageFont

from .scene import LINE_HEIGHT, LineItem, Scene, ShapeItem, TextItem, arrow_head

MARGIN = 20


def _padded_bounds(scene: Scene, margin: float) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = scene.bounds()
    return x0 - margin, y0 - margin, x1 + margin, y1 + margin


# --------------------------------------------------------------------- PNG

_FONT_CANDIDATES = ("arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Helvetica.ttc")


@lru_cache(maxsize=64)
def _font(size: int):
    for name in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def png_size(scene: Scene, scale: float = 2.0, margin: float = MARGIN) -> tuple[int, int]:
    bx0, by0, bx1, by1 = _padded_bounds(scene, margin)
    return max(1, int(round((bx1 - bx0) * scale))), max(1, int(round((by1 - by0) * scale)))


_SCENE = object()  # sentinel: "use the scene's background colour"


def render_png(scene: Scene, scale: float = 2.0, margin: float = MARGIN,
               background=_SCENE) -> Image.Image:
    """``background``: a colour, None for a transparent RGBA image, or (default) the scene's colour."""
    if background is _SCENE:
        background = scene.background
    bx0, by0, bx1, by1 = _padded_bounds(scene, margin)
    width, height = png_size(scene, scale, margin)
    if background is None:
        image = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    else:
        image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)

    def tr(p):
        return ((p[0] - bx0) * scale, (p[1] - by0) * scale)

    for item in scene.items:
        if isinstance(item, LineItem):
            points = list(item.points)
            if item.arrow and len(points) >= 2:
                base, tri = arrow_head(points[-2], points[-1])
                points[-1] = base
                draw.polygon([tr(p) for p in tri], fill=item.color)
            draw.line([tr(p) for p in points], fill=item.color, width=max(1, round(item.width * scale)), joint="curve")
        elif isinstance(item, ShapeItem):
            w = max(1, round(item.width * scale))
            pts = [tr(p) for p in item.points]
            if item.kind == "oval":
                draw.ellipse([pts[0], pts[1]], fill=item.fill, outline=item.outline, width=w)
            else:
                draw.polygon(pts, fill=item.fill, outline=item.outline, width=w)
        elif isinstance(item, TextItem):
            font = _font(max(1, round(item.size * scale)))
            line_h = item.size * LINE_HEIGHT
            top = item.y - (len(item.lines) - 1) * line_h / 2
            anchor = "lm" if item.anchor == "w" else "mm"
            for i, line in enumerate(item.lines):
                draw.text(tr((item.x, top + i * line_h)), line, fill=item.color, font=font, anchor=anchor)
    return image


def export_png(scene: Scene, path: str, scale: float = 2.0, transparent: bool = False) -> None:
    image = render_png(scene, scale=scale, background=None if transparent else scene.background)
    image.save(path, dpi=(int(72 * scale), int(72 * scale)))


# --------------------------------------------------------------------- EPS

def _rgb(color: str) -> str:
    r, g, b = ImageColor.getrgb(color)[:3]
    return f"{r / 255:.4f} {g / 255:.4f} {b / 255:.4f} setrgbcolor"


def _ps_string(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if ch in "()\\":
            out.append("\\" + ch)
        elif 32 <= code < 127:
            out.append(ch)
        elif code < 256:
            out.append(f"\\{code:03o}")  # Latin-1, matches ISOLatin1Encoding
        else:
            out.append("?")
    return "(" + "".join(out) + ")"


_PROLOG = """/reencode { findfont dup length dict begin
  { 1 index /FID ne { def } { pop pop } ifelse } forall
  /Encoding ISOLatin1Encoding def currentdict end definefont pop } bind def
/WFFont /Helvetica reencode
/ctext { dup stringwidth pop 2 div neg 0 rmoveto show } bind def
1 setlinejoin
"""


def render_eps(scene: Scene, margin: float = MARGIN, title: str = "Workflow") -> str:
    bx0, by0, bx1, by1 = _padded_bounds(scene, margin)
    width, height = bx1 - bx0, by1 - by0

    def tr(p):  # PostScript has y pointing up
        return f"{p[0] - bx0:.2f} {by1 - p[1]:.2f}"

    def path(points, close=False):
        cmds = [f"newpath {tr(points[0])} moveto"] + [f"{tr(p)} lineto" for p in points[1:]]
        if close:
            cmds.append("closepath")
        return " ".join(cmds)

    body = [f"{_rgb(scene.background)} newpath 0 0 moveto {width:.2f} 0 lineto {width:.2f} {height:.2f} lineto "
            f"0 {height:.2f} lineto closepath fill"]
    for item in scene.items:
        if isinstance(item, LineItem):
            points = list(item.points)
            if item.arrow and len(points) >= 2:
                base, tri = arrow_head(points[-2], points[-1])
                points[-1] = base
            body.append(f"{_rgb(item.color)} {item.width:.2f} setlinewidth {path(points)} stroke")
            if item.arrow and len(item.points) >= 2:
                body.append(f"{path(tri, close=True)} fill")
        elif isinstance(item, ShapeItem):
            if item.kind == "oval":
                (x0, y0), (x1, y1) = item.points
                cx, cy = tr(((x0 + x1) / 2, (y0 + y1) / 2)).split()
                rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
                shape = (f"newpath matrix currentmatrix {cx} {cy} translate {rx:.2f} {ry:.2f} scale "
                         f"0 0 1 0 360 arc closepath setmatrix")
            else:
                shape = path(item.points, close=True)
            body.append(f"{shape} gsave {_rgb(item.fill)} fill grestore "
                        f"{_rgb(item.outline)} {item.width:.2f} setlinewidth stroke")
        elif isinstance(item, TextItem):
            line_h = item.size * LINE_HEIGHT
            top = item.y - (len(item.lines) - 1) * line_h / 2
            body.append(f"/WFFont findfont {item.size} scalefont setfont {_rgb(item.color)}")
            show = "show" if item.anchor == "w" else "ctext"
            for i, line in enumerate(item.lines):
                baseline = top + i * line_h + item.size * 0.35  # visually centre the cap height
                body.append(f"{tr((item.x, baseline))} moveto {_ps_string(line)} {show}")

    header = (
        "%!PS-Adobe-3.0 EPSF-3.0\n"
        f"%%BoundingBox: 0 0 {int(width + 0.999)} {int(height + 0.999)}\n"
        f"%%HiResBoundingBox: 0 0 {width:.2f} {height:.2f}\n"
        f"%%Title: {title}\n"
        "%%Creator: workflowgen\n"
        "%%LanguageLevel: 2\n"
        "%%EndComments\n"
    )
    return header + _PROLOG + "\n".join(body) + "\nshowpage\n%%EOF\n"


def export_eps(scene: Scene, path: str, title: str = "Workflow") -> None:
    with open(path, "w", encoding="latin-1", newline="\n") as fh:
        fh.write(render_eps(scene, title=title))


# --------------------------------------------------------------------- SVG

def _svg_points(points) -> str:
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in points)


def render_svg(scene: Scene, margin: float = MARGIN, title: str = "Workflow") -> str:
    bx0, by0, bx1, by1 = _padded_bounds(scene, margin)
    width, height = bx1 - bx0, by1 - by0
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="{bx0:.2f} {by0:.2f} {width:.2f} {height:.2f}">',
        f"<title>{escape(title)}</title>",
        f'<rect x="{bx0:.2f}" y="{by0:.2f}" width="{width:.2f}" height="{height:.2f}" fill="{scene.background}"/>',
    ]
    for item in scene.items:
        if isinstance(item, LineItem):
            points = list(item.points)
            tri = None
            if item.arrow and len(points) >= 2:
                base, tri = arrow_head(points[-2], points[-1])
                points[-1] = base
            out.append(f'<polyline points="{_svg_points(points)}" fill="none" stroke="{item.color}" '
                       f'stroke-width="{item.width}" stroke-linejoin="round"/>')
            if tri:
                out.append(f'<polygon points="{_svg_points(tri)}" fill="{item.color}"/>')
        elif isinstance(item, ShapeItem):
            paint = f'fill="{item.fill}" stroke="{item.outline}" stroke-width="{item.width}"'
            if item.kind == "oval":
                (x0, y0), (x1, y1) = item.points
                out.append(f'<ellipse cx="{(x0 + x1) / 2:.2f}" cy="{(y0 + y1) / 2:.2f}" '
                           f'rx="{(x1 - x0) / 2:.2f}" ry="{(y1 - y0) / 2:.2f}" {paint}/>')
            else:
                out.append(f'<polygon points="{_svg_points(item.points)}" {paint} stroke-linejoin="round"/>')
        elif isinstance(item, TextItem):
            line_h = item.size * LINE_HEIGHT
            top = item.y - (len(item.lines) - 1) * line_h / 2
            anchor = "start" if item.anchor == "w" else "middle"
            for i, line in enumerate(item.lines):
                out.append(f'<text x="{item.x:.2f}" y="{top + i * line_h:.2f}" font-family="Helvetica, Arial, '
                           f'sans-serif" font-size="{item.size}" fill="{item.color}" text-anchor="{anchor}" '
                           f'dominant-baseline="central">{escape(line)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def export_svg(scene: Scene, path: str, title: str = "Workflow") -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render_svg(scene, title=title))


# --------------------------------------------------------------------- PDF

# Standard Helvetica advance widths (1/1000 em) for ASCII 32..126.
_HELVETICA_ASCII = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,  # space .. /
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,  # 0 .. ?
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,  # @ .. O
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,  # P .. _
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,  # ` .. o
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,  # p .. ~
]


def _char_width(ch: str) -> int:
    code = ord(ch)
    if 32 <= code <= 126:
        return _HELVETICA_ASCII[code - 32]
    base = unicodedata.normalize("NFD", ch)[:1]  # accented letter: width of its base letter
    if base and 32 <= ord(base) <= 126:
        return _HELVETICA_ASCII[ord(base) - 32]
    return 556


def text_width(text: str, size: float) -> float:
    """Width of ``text`` in Helvetica at ``size`` points."""
    return sum(_char_width(ch) for ch in text) * size / 1000


def _pdf_string(text: str) -> str:
    out = []
    for byte in text.encode("cp1252", errors="replace"):  # WinAnsiEncoding
        ch = chr(byte)
        if ch in "()\\":
            out.append("\\" + ch)
        elif 32 <= byte < 127:
            out.append(ch)
        else:
            out.append(f"\\{byte:03o}")
    return "(" + "".join(out) + ")"


def _pdf_rgb(color: str, op: str) -> str:
    r, g, b = ImageColor.getrgb(color)[:3]
    return f"{r / 255:.4f} {g / 255:.4f} {b / 255:.4f} {op}"


def _pdf_content(scene: Scene, margin: float) -> tuple[str, float, float]:
    bx0, by0, bx1, by1 = _padded_bounds(scene, margin)
    width, height = bx1 - bx0, by1 - by0

    def tr(p):
        return f"{p[0] - bx0:.2f} {by1 - p[1]:.2f}"

    def path(points, close=False):
        cmd = [f"{tr(points[0])} m"] + [f"{tr(p)} l" for p in points[1:]]
        return " ".join(cmd + (["h"] if close else []))

    ops = ["1 j 1 J", f"{_pdf_rgb(scene.background, 'rg')} 0 0 {width:.2f} {height:.2f} re f"]
    for item in scene.items:
        if isinstance(item, LineItem):
            points = list(item.points)
            tri = None
            if item.arrow and len(points) >= 2:
                base, tri = arrow_head(points[-2], points[-1])
                points[-1] = base
            ops.append(f"{_pdf_rgb(item.color, 'RG')} {item.width:.2f} w {path(points)} S")
            if tri:
                ops.append(f"{_pdf_rgb(item.color, 'rg')} {path(tri, close=True)} f")
        elif isinstance(item, ShapeItem):
            if item.kind == "oval":
                (x0, y0), (x1, y1) = item.points
                cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
                k = 0.5523
                shape = (
                    f"{tr((cx + rx, cy))} m "
                    f"{tr((cx + rx, cy + k * ry))} {tr((cx + k * rx, cy + ry))} {tr((cx, cy + ry))} c "
                    f"{tr((cx - k * rx, cy + ry))} {tr((cx - rx, cy + k * ry))} {tr((cx - rx, cy))} c "
                    f"{tr((cx - rx, cy - k * ry))} {tr((cx - k * rx, cy - ry))} {tr((cx, cy - ry))} c "
                    f"{tr((cx + k * rx, cy - ry))} {tr((cx + rx, cy - k * ry))} {tr((cx + rx, cy))} c h"
                )
            else:
                shape = path(item.points, close=True)
            ops.append(f"{_pdf_rgb(item.fill, 'rg')} {_pdf_rgb(item.outline, 'RG')} {item.width:.2f} w {shape} B")
        elif isinstance(item, TextItem):
            line_h = item.size * LINE_HEIGHT
            top = item.y - (len(item.lines) - 1) * line_h / 2
            for i, line in enumerate(item.lines):
                x = item.x if item.anchor == "w" else item.x - text_width(line, item.size) / 2
                baseline = top + i * line_h + item.size * 0.35
                ops.append(f"BT /F1 {item.size} Tf {_pdf_rgb(item.color, 'rg')} {tr((x, baseline))} Td "
                           f"{_pdf_string(line)} Tj ET")
    return "\n".join(ops), width, height


def render_pdf(scene: Scene, margin: float = MARGIN, title: str = "Workflow") -> bytes:
    """Single-page vector PDF using the built-in Helvetica font."""
    content, width, height = _pdf_content(scene, margin)
    stream = content.encode("ascii")
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.2f} {height:.2f}] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        None,  # content stream, written below
        f"<< /Title {_pdf_string(title)} /Producer (workflowgen) >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode("ascii")
        if body is None:
            out += f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
        else:
            out += body.encode("ascii")
        out += b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode("ascii")
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {len(objects)} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode("ascii")
    return bytes(out)


def export_pdf(scene: Scene, path: str, title: str = "Workflow") -> None:
    with open(path, "wb") as fh:
        fh.write(render_pdf(scene, title=title))


EXPORTERS = {"eps": export_eps, "svg": export_svg, "pdf": export_pdf}
