"""Interactive easing curve: key 1 bottom-left, key 2 top-right, two draggable bezier handles.

The curve is drawn in the normalised segment space MotionMate works in (time span 1, value span 1).
All colours come from the widget palette so Houdini's user theme is respected.
"""
import math

from . import core
from .qt_compat import QtCore, QtGui, QtWidgets, Qt, Signal
from .widgets import add_ladder, sample_selected_tab_color, sample_slider_fill_color

HANDLE_RADIUS = 4.5
HIT_RADIUS = 9
KEY_HALF = 3.5
PAD = 14


def _mix(a, b, t):
    """Blend colour a towards b by t."""
    return QtGui.QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
    )


class CurveWidget(QtWidgets.QWidget):
    # side (0 = out, 1 = in), relative slope, relative accel
    handleChanged = Signal(int, float, float)
    dragStarted = Signal(int)
    dragFinished = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(220, 200)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self._out = (core.DEFAULT_SLOPE, core.DEFAULT_ACCEL)   # (rel slope, rel accel)
        self._in = (core.DEFAULT_SLOPE, core.DEFAULT_ACCEL)
        self._tied = False          # IN follows OUT (Tie Values / Tie Handles)
        self._hover = None
        self._drag = None           # side being dragged
        self._held = False          # view is held (not reframed) while a handle/slider is being dragged
        self._view = (0.0, 1.0, 0.0, 1.0)
        self._outline_color = None   # sampled from the theme's selected-tab colour
        self._div = (4, 4)          # grid divisions across the 0..1 box (x, y)
        self.snap_lines = True      # with Ctrl/Cmd held: snap onto grid lines ...
        self.snap_intersections = True   # ... and onto line intersections

    def showEvent(self, e):
        super().showEvent(e)
        if self._outline_color is None:
            # same blue the sliders use for their filled part; fall back to the selected-tab colour
            self._outline_color = sample_slider_fill_color(self) or sample_selected_tab_color(self)

    def sizeHint(self):
        return QtCore.QSize(360, 240)

    # ------------------------------------------------------------------ state
    def setState(self, out, inn, tied):
        """out / inn: (relative slope, relative accel). No signals are emitted."""
        self._out, self._in, self._tied = tuple(out), tuple(inn), bool(tied)
        if not self._held:
            self._reframe()
        self.update()

    def holdView(self, held):
        """Keep the view fixed while True (dragging); reframes when released."""
        held = bool(held)
        if held == self._held:
            return
        self._held = held
        if not held:
            self._reframe()
        self.update()

    def setDivisions(self, nx, ny):
        self._div = (max(1, int(nx)), max(1, int(ny)))
        if hasattr(self, "_div_spins"):          # keep the right-click menu in sync
            for sp, v in zip(self._div_spins, self._div):
                sp.blockSignals(True)
                sp.setValue(v)
                sp.blockSignals(False)
        self.update()

    def divisions(self):
        return self._div

    def _build_menu(self):
        menu = QtWidgets.QMenu(self)
        box = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(box)
        row.setContentsMargins(10, 4, 10, 4)
        row.setSpacing(6)
        row.addWidget(QtWidgets.QLabel("Grid Divisions"))
        self._div_spins = []
        for v in self._div:
            sp = QtWidgets.QSpinBox()
            sp.setRange(1, 64)
            sp.setValue(v)
            sp.setFixedWidth(56)
            sp.setKeyboardTracking(False)
            add_ladder(sp)
            sp.valueChanged.connect(lambda _v: self.setDivisions(*[s.value() for s in self._div_spins]))
            self._div_spins.append(sp)
            row.addWidget(sp)
        act = QtWidgets.QWidgetAction(menu)
        act.setDefaultWidget(box)
        menu.addAction(act)
        menu.addSeparator()
        for text, attr, tip in (
                ("Snap to Lines", "snap_lines", "Ctrl/Cmd while dragging: snap onto the nearest grid line"),
                ("Snap to Intersections", "snap_intersections",
                 "Ctrl/Cmd while dragging: snap onto grid line intersections")):
            a = menu.addAction(text)
            a.setCheckable(True)
            a.setChecked(getattr(self, attr))
            a.setToolTip(tip)
            a.toggled.connect(lambda on, attr=attr: setattr(self, attr, bool(on)))
            setattr(self, "_act_" + attr, a)
        return menu

    def contextMenuEvent(self, e):
        if not hasattr(self, "_menu"):
            self._menu = self._build_menu()
        self._menu.popup(e.globalPos())

    def _in_values(self):
        return self._out if self._tied else self._in

    def _handle_points(self):
        """Handle positions in normalised space: (out, in)."""
        ox, oy = core.handle_vector(*self._out)
        ix, iy = core.handle_vector(*self._in_values())
        return (ox, oy), (1.0 - ix, 1.0 - iy)

    # ------------------------------------------------------------------- view
    def _fit(self):
        """Default view is the 0..1 box (key 1 bottom-left, key 2 top-right); it only grows when a
        handle lies outside it. The equal margin comes from the drawing rect (PAD pixels)."""
        p1, p2 = self._handle_points()
        xs = [0.0, 1.0, p1[0], p2[0]]
        ys = [0.0, 1.0, p1[1], p2[1]]
        return min(xs), max(xs), min(ys), max(ys)

    def _reframe(self):
        self._view = self._fit()

    def _bounds(self):
        return self._view

    def _rect(self):
        return QtCore.QRectF(self.rect()).adjusted(PAD, PAD, -PAD, -PAD)

    def _to_px(self, x, y, b=None, r=None):
        x0, x1, y0, y1 = b or self._bounds()
        r = r or self._rect()
        return QtCore.QPointF(r.left() + (x - x0) / (x1 - x0) * r.width(),
                              r.bottom() - (y - y0) / (y1 - y0) * r.height())

    def _from_px(self, pt, b=None):
        x0, x1, y0, y1 = b or self._bounds()
        r = self._rect()
        return (x0 + (pt.x() - r.left()) / r.width() * (x1 - x0),
                y0 + (r.bottom() - pt.y()) / r.height() * (y1 - y0))

    # ---------------------------------------------------------------- painting
    def paintEvent(self, _e):
        pal = self.palette()
        bg = pal.color(QtGui.QPalette.ColorRole.Base)
        fg = pal.color(QtGui.QPalette.ColorRole.Text)
        accent = pal.color(QtGui.QPalette.ColorRole.Highlight)
        enabled = self.isEnabled()

        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), bg)

        b = self._bounds()
        r = self._rect()
        p.save()
        p.setClipRect(self.rect().adjusted(1, 1, -1, -1))

        # grid: minor every 0.25, strong lines on the 0 and 1 value/time levels
        minor = _mix(bg, fg, 0.10)
        major = _mix(bg, fg, 0.28)
        x0, x1, y0, y1 = b
        step = 1.0 / self._div[0]
        n = int(math.floor(x0 / step))
        while n * step <= x1:
            v = n * step
            p.setPen(QtGui.QPen(major if abs(v) < 1e-9 or abs(v - 1) < 1e-9 else minor, 1))
            px = self._to_px(v, 0, b, r).x()
            p.drawLine(QtCore.QPointF(px, r.top()), QtCore.QPointF(px, r.bottom()))
            n += 1
        step = 1.0 / self._div[1]
        n = int(math.floor(y0 / step))
        while n * step <= y1:
            v = n * step
            p.setPen(QtGui.QPen(major if abs(v) < 1e-9 or abs(v - 1) < 1e-9 else minor, 1))
            py = self._to_px(0, v, b, r).y()
            p.drawLine(QtCore.QPointF(r.left(), py), QtCore.QPointF(r.right(), py))
            n += 1

        k0 = self._to_px(0, 0, b, r)
        k1 = self._to_px(1, 1, b, r)

        # outline of the 0..1 area in the theme's slider-fill colour
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(self._outline_color or pal.color(QtGui.QPalette.ColorRole.Button), 2))
        p.drawRect(QtCore.QRectF(k0.x(), k1.y(), k1.x() - k0.x(), k0.y() - k1.y()))
        (ox, oy), (ix, iy) = self._handle_points()
        h_out = self._to_px(ox, oy, b, r)
        h_in = self._to_px(ix, iy, b, r)

        # handle stems
        stem = QtGui.QPen(accent, 1)
        p.setPen(stem)
        p.drawLine(k0, h_out)
        if self._tied:
            ghost = QtGui.QPen(_mix(bg, accent, 0.55), 1, Qt.PenStyle.DashLine)
            p.setPen(ghost)
        p.drawLine(k1, h_in)

        # the curve
        path = QtGui.QPainterPath(k0)
        path.cubicTo(h_out, h_in, k1)
        p.setPen(QtGui.QPen(fg if enabled else _mix(bg, fg, 0.5), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        # keys (small squares like the Animation Editor)
        p.setPen(QtGui.QPen(bg, 1))
        p.setBrush(fg)
        for k in (k0, k1):
            p.drawRect(QtCore.QRectF(k.x() - KEY_HALF, k.y() - KEY_HALF, KEY_HALF * 2, KEY_HALF * 2))

        # handle knobs
        for side, pt in ((0, h_out), (1, h_in)):
            active = side in (self._hover, self._drag)
            tied = self._tied and side == 1
            col = _mix(bg, accent, 0.55) if tied else accent
            p.setPen(QtGui.QPen(fg if active else bg, 1.5 if active else 1))
            p.setBrush(col)
            rad = HANDLE_RADIUS + (1.5 if active else 0)
            p.drawEllipse(pt, rad, rad)

        p.restore()
        p.setPen(QtGui.QPen(major, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    # ------------------------------------------------------------------- mouse
    def _hit(self, pos):
        p1, p2 = self._handle_points()
        cands = [(0, self._to_px(*p1))]
        if not self._tied:
            cands.append((1, self._to_px(*p2)))
        best, bd = None, HIT_RADIUS
        for side, pt in cands:
            d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
            if d <= bd:
                best, bd = side, d
        return best

    @staticmethod
    def _snap_active(e):
        # Ctrl on Windows/Linux, Command on macOS (Qt maps Cmd to ControlModifier unless
        # AA_MacDontSwapCtrlAndMeta is set, so check both)
        mods = e.modifiers()
        return bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))

    SNAP_BOX_PX = 10   # within this many pixels (per axis) of an intersection -> snap to the intersection

    def _snap(self, x, y, side=None):
        """Ctrl/Cmd snapping in normalised coords.

        Near a grid intersection (inside a SNAP_BOX_PX box) the point snaps to it; otherwise it
        snaps onto the nearest single grid line (vertical or horizontal) and stays free along it.
        IN handle coordinates are measured from the end key, which sits on the grid, so snapping
        the absolute position is equivalent.
        """
        nx, ny = self._div
        sx, sy = round(x * nx) / nx, round(y * ny) / ny
        x0, x1, y0, y1 = self._bounds()
        r = self._rect()
        dpx = abs(sx - x) * r.width() / (x1 - x0)      # pixel distance to nearest vertical line
        dpy = abs(sy - y) * r.height() / (y1 - y0)     # pixel distance to nearest horizontal line
        if self.snap_intersections and dpx <= self.SNAP_BOX_PX and dpy <= self.SNAP_BOX_PX:
            return sx, sy
        if not self.snap_lines:
            return x, y
        return (sx, y) if dpx <= dpy else (x, sy)

    def mouseMoveEvent(self, e):
        pos = e.position() if hasattr(e, "position") else QtCore.QPointF(e.pos())
        if self._drag is not None:
            x, y = self._from_px(pos)
            if self._snap_active(e):
                x, y = self._snap(x, y, self._drag)
            if self._drag == 1:
                x, y = 1.0 - x, 1.0 - y   # IN handle is measured back from the end key
            rel, accel = core.handle_from_vector(x, y)
            if self._drag == 0:
                self._out = (rel, accel)
            else:
                self._in = (rel, accel)
            self.handleChanged.emit(self._drag, rel, accel)
            self.update()
            return
        hit = self._hit(pos)
        if hit != self._hover:
            self._hover = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position() if hasattr(e, "position") else QtCore.QPointF(e.pos())
        hit = self._hit(pos)
        if hit is None:
            return
        self._held = True   # no reframing until the handle is released
        self._drag = hit
        self.dragStarted.emit(hit)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is None:
            return
        side, self._drag = self._drag, None
        self.holdView(False)    # reframe now that the handle is released
        self.dragFinished.emit(side)
        self.update()

    def leaveEvent(self, _e):
        if self._hover is not None and self._drag is None:
            self._hover = None
            self.update()
