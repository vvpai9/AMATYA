"""gui/reactor.py — 3D Reactor Core and Particle Orb Visualizers.

Brings together:
1. FatihMakes' iconic 3-D Gyroscope Mechanical Arc Reactor Core:
   - True 3-D perspective projection with dual rotating gyroscope rings.
   - Central holographic sphere with audio-reactive pulsing heart.
   - Lower projector platform with real-time spectrum ticks and hologram beam.
   - Orbit ring with high-speed orbiting photon tracers and drifting motes.
2. Aman Kumar's Perplexity 3D Celestial Particle Sphere:
   - 1,500+ Fibonacci organic surface particles in volumetric depth sorting.
   - Dynamic breathing wave and spherical harmonic audio ripple reactivity.
   - Ambient starlight motes and multi-spectral palette.
"""
from __future__ import annotations

import math
import numpy as np
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap,
    QRadialGradient,
)

from gui.theme import C

_DISPLAY = ["Bahnschrift", "Segoe UI", "SF Pro Display", "Helvetica Neue",
            "Noto Sans", "DejaVu Sans"]

_PITCH = math.radians(17.0)     # the camera looks down at the platform
_CAM_D = 4.2                    # perspective distance, in core radii
_N_RING = 72                    # points on a ring
_N_GLOBE = 44                   # points on a globe line
_FLOOR_Y = -1.02                # the platform, below the sphere's centre
_SPHERE = 0.46                  # sphere radius, in core radii


def _rx(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _ry(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _rz(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def _with_alpha(col: QColor, a: float) -> QColor:
    c = QColor(col)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


# ─────────────────────────────────────────────────────────────────────────────
# 1. FatihMakes' 3-D Gyroscope Arc Reactor Core
# ─────────────────────────────────────────────────────────────────────────────
class FatihReactor3D:
    """State + renderer for FatihMakes' mechanical gyroscope 3D reactor core."""

    TOP = 1.05
    BOTTOM = 2.05

    def __init__(self):
        t = np.linspace(0.0, 2 * math.pi, _N_RING, endpoint=False)
        self._ring = np.vstack([np.cos(t), np.zeros_like(t), np.sin(t)])   # unit circle, XZ plane
        g = np.linspace(0.0, 2 * math.pi, _N_GLOBE, endpoint=False)
        self._glat = []
        for lat in (-58, -30, 0, 30, 58):
            la = math.radians(lat)
            self._glat.append(np.vstack([np.cos(g) * math.cos(la),
                                         np.full_like(g, math.sin(la)),
                                         np.sin(g) * math.cos(la)]))
        self._glon = []
        for k in range(6):
            lo = k * math.pi / 6
            self._glon.append(np.vstack([np.cos(g) * math.cos(lo),
                                         np.sin(g),
                                         np.cos(g) * math.sin(lo)]))
        rng = np.random.default_rng(57)
        self._motes = [(float(rng.uniform(1.18, 1.55)), float(rng.uniform(0, 2 * math.pi)),
                        float(rng.uniform(-0.55, 0.55)), float(rng.uniform(0.25, 0.9)))
                       for _ in range(22)]
        self.spin = 0.0
        self._view = _rx(_PITCH)
        self._cache_key = None
        self._under: QPixmap | None = None      # platform + back half of the latitudes
        self._lat_front: QPixmap | None = None  # front half of the latitudes
        self._box = QRectF()

    def step(self, dt: float, speaking: bool, thinking: bool, muted: bool) -> None:
        dt = min(0.10, max(0.0, dt))
        rate = 0.12 if muted else (1.40 if thinking else (0.75 if speaking else 0.32))
        self.spin += dt * rate

    def _project(self, pts: np.ndarray, cx: float, cy: float, r: float):
        cam = self._view @ pts
        x, y, z = cam[0], cam[1], cam[2]
        s = _CAM_D / (_CAM_D - z)
        return cx + x * s * r, cy - y * s * r, z, s

    def _cued(self, p: QPainter, X: np.ndarray, Y: np.ndarray, Z: np.ndarray,
              col: QColor, a_front: float, a_back: float, width: float, which: str):
        n = len(X)
        pen_front = QPen(_with_alpha(col, a_front), width)
        pen_back = QPen(_with_alpha(col, a_back), max(1.0, width * 0.75))
        draw_front = which in ("both", "front")
        draw_back = which in ("both", "back")
        for i in range(n):
            j = (i + 1) % n
            z_mid = (Z[i] + Z[j]) * 0.5
            is_front = z_mid >= 0.0
            if is_front and draw_front:
                p.setPen(pen_front)
                p.drawLine(QLineF(X[i], Y[i], X[j], Y[j]))
            elif not is_front and draw_back:
                p.setPen(pen_back)
                p.drawLine(QLineF(X[i], Y[i], X[j], Y[j]))

    def _ensure_cache(self, r: float, main: QColor, acc: QColor, white: QColor):
        rx, ry = int(r * 2.8), int(r * 2.8)
        w, h = rx * 2, ry * 2
        key = (w, h, main.rgb(), acc.rgb())
        if self._cache_key == key and self._under is not None:
            return
        self._cache_key = key
        cx, cy = float(rx), float(ry)
        self._box = QRectF(0, 0, w, h)

        self._under = QPixmap(w, h)
        self._under.fill(Qt.GlobalColor.transparent)
        pu = QPainter(self._under)
        pu.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        self._lat_front = QPixmap(w, h)
        self._lat_front.fill(Qt.GlobalColor.transparent)
        pf = QPainter(self._lat_front)
        pf.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        plat_r = np.array([0.72, 1.10, 1.48, 1.82])
        for pr in plat_r:
            pts = np.vstack([self._ring[0] * pr, np.full(_N_RING, _FLOOR_Y), self._ring[2] * pr])
            X, Y, Z, _s = self._project(pts, cx, cy, r)
            self._cued(pu, X, Y, Z, main, 0.45, 0.22, 1.1, "both")

        n_spokes = 16
        for k in range(n_spokes):
            ang = k * 2 * math.pi / n_spokes
            pts = np.array([[math.cos(ang) * plat_r[0], math.cos(ang) * plat_r[-1]],
                            [_FLOOR_Y, _FLOOR_Y],
                            [math.sin(ang) * plat_r[0], math.sin(ang) * plat_r[-1]]])
            X, Y, Z, _ = self._project(pts, cx, cy, r)
            self._cued(pu, X, Y, Z, main, 0.35, 0.16, 1.0, "both")

        n_ticks = 48
        for k in range(n_ticks):
            ang = k * 2 * math.pi / n_ticks
            pts = np.array([[math.cos(ang) * 1.84, math.cos(ang) * 1.94],
                            [_FLOOR_Y, _FLOOR_Y],
                            [math.sin(ang) * 1.84, math.sin(ang) * 1.94]])
            X, Y, Z, _ = self._project(pts, cx, cy, r)
            self._cued(pu, X, Y, Z, acc, 0.50, 0.20, 1.0, "both")

        for pts in self._glat:
            X, Y, Z, _ = self._project(pts * _SPHERE, cx, cy, r)
            self._cued(pu, X, Y, Z, main, 0.40, 0.18, 1.0, "back")
            self._cued(pf, X, Y, Z, main, 0.40, 0.18, 1.0, "front")

        pu.end()
        pf.end()

    def paint(self, p: QPainter, cx: float, cy: float, r: float,
              main: QColor, acc: QColor, white: QColor, amp: float, live: bool,
              name: str = "") -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._ensure_cache(r, main, acc, white)
        spin = self.spin

        p.drawPixmap(int(cx - self._box.width() / 2), int(cy - self._box.height() / 2), self._under)

        fx, fy, _, _ = self._project(np.array([[0.0], [_FLOOR_Y], [0.0]]), cx, cy, r)
        fx, fy = float(fx[0]), float(fy[0])
        beam_w = r * 0.30
        top = cy - r * 0.05
        hg = QLinearGradient(fx - beam_w, 0, fx + beam_w, 0)
        hg.setColorAt(0.0, _with_alpha(main, 0.0))
        hg.setColorAt(0.5, _with_alpha(main, 0.16 + 0.22 * amp))
        hg.setColorAt(1.0, _with_alpha(main, 0.0))
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(hg))
        steps, hgt = 8, fy - top
        for k in range(steps):
            p.setOpacity(((k + 1) / steps) ** 1.6)
            p.drawRect(QRectF(fx - beam_w, top + hgt * k / steps, beam_w * 2, hgt / steps + 0.5))
        p.restore()

        rings = (
            (self._project(_ry(spin * 0.9) @ _rz(math.radians(64)) @ (self._ring * 0.90), cx, cy, r),
             acc, 0.80, 1.7),
            (self._project(_ry(-spin * 1.25) @ _rx(math.radians(58)) @ (self._ring * 0.78), cx, cy, r),
             main, 0.62, 1.3),
            (self._project(self._ring * 1.08, cx, cy, r), main, 0.45, 1.1),
        )

        spin_g = _ry(spin * 0.6)
        meridians = [self._project(spin_g @ (pts * _SPHERE), cx, cy, r) for pts in self._glon]

        for (X, Y, Z, _s), col, a, w in rings:
            self._cued(p, X, Y, Z, col, a, a * 0.55, w, "back")
        for X, Y, Z, _s in meridians:
            self._cued(p, X, Y, Z, main, 0.5, 0.16, 1.0, "back")

        sr = r * _SPHERE
        shade = QRadialGradient(QPointF(cx, cy), sr, QPointF(cx - sr * 0.38, cy - sr * 0.42))
        shade.setColorAt(0.0, _with_alpha(white, 0.55 + 0.3 * amp))
        shade.setColorAt(0.18, _with_alpha(main, 0.55 + 0.25 * amp))
        shade.setColorAt(0.70, _with_alpha(main, 0.16))
        shade.setColorAt(1.0, _with_alpha(main, 0.05))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(shade))
        p.drawEllipse(QPointF(cx, cy), sr, sr)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(main, 0.65), 1.3))
        p.drawEllipse(QPointF(cx, cy), sr, sr)

        hr = sr * (0.20 + 0.16 * amp) * 2.4
        heart = QRadialGradient(cx, cy, hr)
        heart.setColorAt(0.0, _with_alpha(white, 0.95))
        heart.setColorAt(0.25, _with_alpha(acc if live else main, 0.75))
        heart.setColorAt(1.0, _with_alpha(main, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(heart))
        p.drawEllipse(QPointF(cx, cy), hr, hr)

        p.drawPixmap(int(cx - self._box.width() / 2), int(cy - self._box.height() / 2), self._lat_front)
        for X, Y, Z, _s in meridians:
            self._cued(p, X, Y, Z, main, 0.46, 0.16, 1.0, "front")
        for (X, Y, Z, _s), col, a, w in rings:
            self._cued(p, X, Y, Z, col, a, a * 0.55, w, "front")

        (X, Y, Z, _s), _c, _a, _w = rings[2]
        p.setPen(Qt.PenStyle.NoPen)
        for k in range(3):
            i = int((k * _N_RING / 3 + spin * 7.0) % _N_RING)
            depth = float(Z[i])
            rad = (2.2 + 1.6 * max(0.0, depth)) * 3
            x, y = float(X[i]), float(Y[i])
            tg = QRadialGradient(x, y, rad)
            tg.setColorAt(0.0, _with_alpha(white, 0.9 if depth >= 0 else 0.35))
            tg.setColorAt(0.35, _with_alpha(acc, 0.6 if depth >= 0 else 0.2))
            tg.setColorAt(1.0, _with_alpha(acc, 0.0))
            p.setBrush(QBrush(tg))
            p.drawEllipse(QPointF(x, y), rad, rad)

        a = np.array([ph + spin * sp for _r0, ph, _y, sp in self._motes])
        r0 = np.array([m[0] for m in self._motes])
        pts = np.vstack([np.cos(a) * r0, np.array([m[2] for m in self._motes]), np.sin(a) * r0])
        MX, MY, MZ, _ = self._project(pts, cx, cy, r)
        for x, y, d in zip(MX.tolist(), MY.tolist(), MZ.tolist()):
            d = max(0.0, d)
            p.setBrush(QBrush(_with_alpha(main, 0.25 + 0.35 * d)))
            p.drawEllipse(QPointF(x, y), 1.1 + 0.8 * d, 1.1 + 0.8 * d)

        if name:
            nx, ny, _, _ = self._project(np.array([[0.0], [_FLOOR_Y], [1.2]]), cx, cy, r)
            f = QFont()
            f.setFamilies(_DISPLAY)
            px = max(10, int(r * 0.11))
            f.setPixelSize(px)
            f.setWeight(QFont.Weight.Light)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(2.0, round(r * 0.035)))
            p.setFont(f)
            p.setPen(QPen(_with_alpha(white, 0.78 + 0.2 * min(1.0, amp * 2))))
            p.drawText(QRectF(cx - r * 1.6, float(ny[0]) + r * 0.10, r * 3.2, px * 1.8),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, name)
        p.restore()


# ─────────────────────────────────────────────────────────────────────────────
# 2. Aman Kumar's Perplexity 3D Celestial Particle Sphere
# ─────────────────────────────────────────────────────────────────────────────
class ParticleOrb3D:
    """Perplexity 3D Point-Cloud Particle Sphere renderer. Contributed by Aman Kumar."""

    TOP = 1.15
    BOTTOM = 1.15

    def __init__(self, n_points: int = 1500):
        self.n_points = n_points

        phi = math.pi * (3.0 - math.sqrt(5.0))  # Golden angle ~ 2.399963
        i = np.arange(n_points)
        y = 1.0 - (i / float(n_points - 1)) * 2.0  # from +1 down to -1

        rng = np.random.default_rng(101)

        theta = phi * i + rng.uniform(-0.045, 0.045, n_points)
        y = np.clip(y + rng.uniform(-0.02, 0.02, n_points), -1.0, 1.0)
        r_plane = np.sqrt(np.maximum(0.0, 1.0 - y * y))

        x = np.cos(theta) * r_plane
        z = np.sin(theta) * r_plane

        rad_dist = 1.0 + rng.normal(0.0, 0.038, n_points)
        self._base_pts = np.vstack([x, y, z]) * rad_dist

        self._azimuth = np.arctan2(z, x)
        self._polar = np.arccos(np.clip(y, -1.0, 1.0))
        self._pt_sizes = rng.uniform(0.85, 1.25, n_points)
        self._twinkle = rng.uniform(0.0, 2 * math.pi, n_points)

        n_motes = 50
        m_i = np.arange(n_motes)
        m_y = 1.0 - (m_i / float(n_motes - 1)) * 2.0
        m_r = np.sqrt(np.maximum(0.0, 1.0 - m_y * m_y))
        m_th = phi * m_i * 1.618
        m_rad = rng.uniform(1.15, 1.40, n_motes)
        self._mote_pts = np.vstack([np.cos(m_th) * m_r, m_y, np.sin(m_th) * m_r]) * m_rad
        self._mote_twinkle = rng.uniform(0.0, 2 * math.pi, n_motes)

        self.spin = 0.0
        self.time = 0.0

    def step(self, dt: float, speaking: bool, thinking: bool, muted: bool) -> None:
        dt = min(0.10, max(0.0, dt))
        rate = 0.12 if muted else (1.20 if thinking else (0.65 if speaking else 0.28))
        self.spin += dt * rate
        self.time += dt

    def paint(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        main: QColor,
        acc: QColor,
        white: QColor,
        amp: float,
        live: bool,
        name: str = "",
    ) -> None:
        amp = max(0.0, min(1.0, amp))
        t = self.time
        spin = self.spin

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        breath = 1.0 + 0.045 * math.sin(t * 1.8) + amp * 0.22
        wave1 = np.sin(self._polar * 3.5 + self._azimuth * 2.0 + t * 4.2) * (0.045 + amp * 0.18)
        wave2 = np.cos(self._polar * 5.0 - self._azimuth * 3.0 + t * 2.8) * (0.025 + amp * 0.12)
        r_dyn = (1.0 + wave1 + wave2) * breath

        pts = self._base_pts * r_dyn

        R_rot = _ry(spin * 0.85) @ _rx(math.radians(16.0)) @ _rz(spin * 0.20)
        pts_rot = R_rot @ pts

        X = pts_rot[0]
        Y = pts_rot[1]
        Z = pts_rot[2]

        scale = _CAM_D / (_CAM_D - Z)
        proj_x = cx + X * scale * r
        proj_y = cy - Y * scale * r

        order = np.argsort(Z)

        grad_rad = r * (0.40 + amp * 0.35)
        core_g = QRadialGradient(QPointF(cx, cy), grad_rad)
        core_g.setColorAt(0.0, _with_alpha(white, 0.30 + amp * 0.40))
        core_g.setColorAt(0.35, _with_alpha(acc if live else main, 0.22 + amp * 0.30))
        core_g.setColorAt(0.70, _with_alpha(main, 0.08))
        core_g.setColorAt(1.0, _with_alpha(main, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(core_g))
        p.drawEllipse(QPointF(cx, cy), grad_rad, grad_rad)

        tw = np.sin(self._twinkle + t * 3.2) * 0.15
        z_norm = np.clip((Z + 1.1) / 2.2, 0.0, 1.0)
        alphas = np.clip(0.12 + 0.80 * (z_norm ** 1.35) + tw + amp * 0.20, 0.05, 1.0)

        p.setPen(Qt.PenStyle.NoPen)
        main_r, main_g, main_b = main.red(), main.green(), main.blue()
        acc_r, acc_g, acc_b   = acc.red(), acc.green(), acc.blue()
        w_r, w_g, w_b         = white.red(), white.green(), white.blue()

        for idx in order:
            px = float(proj_x[idx])
            py = float(proj_y[idx])
            zn = float(z_norm[idx])
            al = float(alphas[idx])
            base_sz = float(self._pt_sizes[idx])
            sz = max(0.9, base_sz * float(scale[idx]) * (1.1 + amp * 0.8))

            if zn > 0.85 and live:
                cr = int(w_r * 0.8 + acc_r * 0.2)
                cg = int(w_g * 0.8 + acc_g * 0.2)
                cb = int(w_b * 0.8 + acc_b * 0.2)
            elif zn > 0.45:
                blend_k = (zn - 0.45) / 0.40
                cr = int(main_r * (1 - blend_k) + acc_r * blend_k)
                cg = int(main_g * (1 - blend_k) + acc_g * blend_k)
                cb = int(main_b * (1 - blend_k) + acc_b * blend_k)
            else:
                cr, cg, cb = main_r, main_g, main_b

            col = QColor(cr, cg, cb)
            col.setAlphaF(al)
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(px, py), sz * 0.5, sz * 0.5)

        m_rot = R_rot @ self._mote_pts
        m_scale = _CAM_D / (_CAM_D - m_rot[2])
        m_px = cx + m_rot[0] * m_scale * r
        m_py = cy - m_rot[1] * m_scale * r
        m_al = np.clip(0.20 + 0.45 * np.sin(self._mote_twinkle + t * 2.0), 0.05, 0.85)

        for i in range(len(m_px)):
            col = QColor(white if i % 3 == 0 else acc)
            col.setAlphaF(float(m_al[i]))
            p.setBrush(QBrush(col))
            msz = 1.2 * float(m_scale[i])
            p.drawEllipse(QPointF(float(m_px[i]), float(m_py[i])), msz, msz)

        p.restore()


# ─────────────────────────────────────────────────────────────────────────────
# 3. Master 3-D Visualizer Router
# ─────────────────────────────────────────────────────────────────────────────
class Reactor3D:
    """Master 3D visualizer that routes dynamically between FatihMakes' Gyroscope
    Arc Reactor and Aman Kumar's Perplexity Celestial Particle Sphere.
    """

    TOP = 1.15
    BOTTOM = 2.05

    def __init__(self, mode: str = "gyro"):
        self.mode = mode
        self._gyro = FatihReactor3D()
        self._particle = ParticleOrb3D()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        if mode in ("particle", "celestial", "siri_orb", "orb_3d"):
            self.TOP = ParticleOrb3D.TOP
            self.BOTTOM = ParticleOrb3D.BOTTOM
        else:
            self.TOP = FatihReactor3D.TOP
            self.BOTTOM = FatihReactor3D.BOTTOM

    def step(self, dt: float, speaking: bool, thinking: bool, muted: bool) -> None:
        if self.mode in ("particle", "celestial", "siri_orb", "orb_3d"):
            self._particle.step(dt, speaking, thinking, muted)
        else:
            self._gyro.step(dt, speaking, thinking, muted)

    def paint(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        main: QColor,
        acc: QColor,
        white: QColor,
        amp: float,
        live: bool,
        name: str = "",
    ) -> None:
        if self.mode in ("particle", "celestial", "siri_orb", "orb_3d"):
            self._particle.paint(p, cx, cy, r, main, acc, white, amp, live, name)
        else:
            self._gyro.paint(p, cx, cy, r, main, acc, white, amp, live, name)
