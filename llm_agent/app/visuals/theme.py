"""Tema, primitivas de desenho em pixels e codificação PNG/JPEG otimizada."""
from __future__ import annotations

import base64
import io

import matplotlib

matplotlib.use("Agg")  # sem display: roda em container
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

DPI = 100

THEMES = {
    "light": {
        "bg": "#F3F5F8", "card": "#FFFFFF", "border": "#DDE2EA", "text": "#1F2933", "muted": "#6B7785",
        "grid": "#E6EAF0", "accent": "#2563EB", "ok": "#1E9E5A", "warn": "#E8890C", "bad": "#D6372F",
        "pv1": "#DB2777", "pv2": "#6D28D9", "solarman": "#2F6FDB", "sungrow": "#E8890C",
        "temp_in": "#DB2777", "temp_out": "#0E7FB8", "neutral": "#9AA5B1", "chip": "#EEF1F6",
    },
    "dark": {
        "bg": "#111111", "card": "#1C1C1E", "border": "#2C2C2E", "text": "#F2F2F2", "muted": "#9A9AA0",
        "grid": "#2C2C2E", "accent": "#3B82F6", "ok": "#34C759", "warn": "#FF9F0A", "bad": "#FF453A",
        "pv1": "#E91E63", "pv2": "#8E5CF0", "solarman": "#4C7BEA", "sungrow": "#F5A524",
        "temp_in": "#F06292", "temp_out": "#4FC3F7", "neutral": "#6B7280", "chip": "#2A2A2D",
    },
}

CALENDAR_COLORS = ["#4C8DFF", "#F5A524", "#34C759", "#E91E63", "#8E5CF0", "#18B6C9", "#FF6B5B", "#A3B84A"]


def palette(name: str) -> dict:
    return THEMES.get(name, THEMES["light"])


class Canvas:
    """Folha em pixels (origem no topo-esquerdo): cartões e textos num eixo, gráficos em eixos filhos."""

    def __init__(self, width: int, height: int, theme: str):
        self.w, self.h = width, height
        self.c = palette(theme)
        self.fig = plt.figure(figsize=(width / DPI, height / DPI), dpi=DPI, facecolor=self.c["bg"])
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, width)
        self.ax.set_ylim(height, 0)
        self.ax.axis("off")

    # --- primitivas ----------------------------------------------------------
    def card(self, x, y, w, h, *, fill=None, edge=None, radius=14, lw=1.0, z=1):
        self.ax.add_patch(
            FancyBboxPatch(
                (x, y), w, h,
                boxstyle=f"round,pad=0,rounding_size={radius}",
                facecolor=fill or self.c["card"], edgecolor=edge or self.c["border"], linewidth=lw, zorder=z,
            )
        )

    def text(self, x, y, s, *, size=11, color=None, weight="normal", ha="left", va="center", z=5, alpha=1.0):
        self.ax.text(x, y, s, fontsize=size, color=color or self.c["text"], fontweight=weight, ha=ha, va=va, zorder=z, alpha=alpha)

    def dot(self, x, y, r, color, z=5):
        self.ax.add_patch(plt.Circle((x, y), r, color=color, zorder=z, lw=0))

    def rect(self, x, y, w, h, color, *, radius=0, z=3, alpha=1.0):
        patch = FancyBboxPatch(
            (x, y), w, h, boxstyle=f"round,pad=0,rounding_size={radius}",
            facecolor=color, edgecolor="none", zorder=z, alpha=alpha,
        )
        self.ax.add_patch(patch)

    def line(self, x0, y0, x1, y1, color=None, lw=1.0, z=2):
        self.ax.plot([x0, x1], [y0, y1], color=color or self.c["grid"], lw=lw, zorder=z, solid_capstyle="round")

    def chart_axes(self, x, y, w, h):
        """Eixo de gráfico posicionado em pixels (x, y = canto superior esquerdo)."""
        ax = self.fig.add_axes([x / self.w, 1 - (y + h) / self.h, w / self.w, h / self.h], facecolor="none")
        ax.set_zorder(6)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(self.c["border"])
        ax.tick_params(colors=self.c["muted"], labelsize=8, length=0)
        ax.grid(True, color=self.c["grid"], lw=0.8)
        ax.set_axisbelow(True)
        return ax

    def measure(self, s, size=11, weight="normal") -> float:
        """Largura real do texto em pixels (depende da fonte instalada)."""
        probe = self.ax.text(0, 0, s, fontsize=size, fontweight=weight)
        width = probe.get_window_extent(self.fig.canvas.get_renderer()).width
        probe.remove()
        return width

    def fit(self, s, max_px, size=11, weight="normal") -> str:
        """Corta o texto com reticências para caber em max_px."""
        if self.measure(s, size, weight) <= max_px:
            return s
        while len(s) > 1 and self.measure(s + "…", size, weight) > max_px:
            s = s[:-1]
        return s.rstrip() + "…"

    def value_unit(self, x, y, value, unit, *, size=24, unit_size=11, color=None, weight="bold"):
        """Valor grande seguido da unidade, sem sobreposição (baseline comum)."""
        self.text(x, y, value, size=size, weight=weight, color=color, va="baseline")
        if unit:
            width = self.measure(value, size, weight)
            self.text(x + width + 6, y, unit, size=unit_size, color=self.c["muted"], va="baseline")

    def placeholder(self, x, y, w, h, message):
        self.text(x + w / 2, y + h / 2, message, size=10, color=self.c["muted"], ha="center")

    def close(self):
        plt.close(self.fig)


def break_gaps(points, max_gap_s: float):
    """(xs, ys) com NaN onde há lacuna maior que max_gap_s — evita ligar trechos sem dados."""
    import numpy as np

    xs, ys = [], []
    previous = None
    for when, value in points:
        if previous is not None and (when - previous).total_seconds() > max_gap_s:
            xs.append(previous)
            ys.append(np.nan)
        xs.append(when)
        ys.append(value)
        previous = when
    return xs, ys


def axis_unit(ax, text, color):
    """Rótulo de unidade dentro da área do gráfico (canto superior direito)."""
    ax.text(1.0, 1.02, text, transform=ax.transAxes, ha="right", va="bottom", fontsize=8, color=color)


def encode(canvas: Canvas, max_kb: int = 700) -> tuple[bytes, str]:
    """PNG; se passar de `max_kb`, quantiza e, em último caso, JPEG com qualidade decrescente."""
    from PIL import Image

    buffer = io.BytesIO()
    canvas.fig.savefig(buffer, format="png", dpi=DPI, facecolor=canvas.fig.get_facecolor())
    canvas.close()
    data = buffer.getvalue()
    if len(data) <= max_kb * 1024:
        return data, "image/png"

    image = Image.open(io.BytesIO(data)).convert("RGB")
    quantized = io.BytesIO()
    image.quantize(colors=128, method=Image.Quantize.MEDIANCUT).save(quantized, format="PNG", optimize=True)
    if quantized.tell() <= max_kb * 1024:
        return quantized.getvalue(), "image/png"

    for quality in (88, 80, 70, 60, 50):
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=quality, optimize=True)
        if out.tell() <= max_kb * 1024 or quality == 50:
            return out.getvalue(), "image/jpeg"
    raise RuntimeError("não foi possível codificar a imagem")  # inalcançável


def to_base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
