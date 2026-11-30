"""Small reusable Qt widgets that mimic Houdini's parameter pane controls.

Colours/fonts are intentionally NOT hard coded: inside Houdini the application
stylesheet styles all of these natively.
"""
import os

from .qt_compat import QtCore, QtGui, QtWidgets, Qt, Signal

ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")
LABEL_WIDTH = 152
ROW_SPACING = 6


def houdini_icon(name, fallback_text=""):
    """A Houdini built in icon by name (e.g. BUTTONS_undo), else an empty icon + text fallback."""
    try:
        import hou
        if hou.isUIAvailable():
            return hou.qt.Icon(name), ""
    except Exception:
        pass
    return QtGui.QIcon(), fallback_text


def svg_icon(filename):
    path = os.path.join(ICON_DIR, filename)
    icon = QtGui.QIcon(path)
    return icon


def icon_button(icon_name=None, fallback="", tooltip="", svg=None, size=24):
    btn = QtWidgets.QToolButton()
    btn.setToolTip(tooltip)
    btn.setAutoRaise(False)
    btn.setFixedSize(size, size)
    if svg:
        icon = svg_icon(svg)
        btn.setIcon(icon)
        btn.setIconSize(QtCore.QSize(size - 6, size - 6))
        if icon.isNull():
            btn.setText(fallback)
    else:
        icon, text = houdini_icon(icon_name, fallback)
        if text:
            btn.setText(text)
        else:
            btn.setIcon(icon)
    return btn


def text_button(text, tooltip=""):
    btn = QtWidgets.QPushButton(text)
    btn.setToolTip(tooltip)
    btn.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
    return btn


class ParmLabel(QtWidgets.QLabel):
    """Right aligned parameter label; every label gets the width of the longest standard label
    ("Relative Acceleration") measured with the *themed* font, so the label column is as narrow
    as it can be in the user's Houdini font/UI scale."""
    WIDEST = "Selection Source"     # default: the longest label outside the easing groups

    def __init__(self, text, widest=None, tooltip=""):
        super().__init__(text)
        self._widest = widest or self.WIDEST
        if tooltip:
            self.setToolTip(tooltip)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def showEvent(self, e):
        super().showEvent(e)
        w = self.fontMetrics().horizontalAdvance(self._widest) + 8
        if self.width() != w or self.minimumWidth() != w:
            self.setFixedWidth(w)


def param_label(text, widest=None, tooltip=""):
    return ParmLabel(text, widest, tooltip)


def h_separator():
    line = QtWidgets.QFrame()
    line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
    line.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
    return line


def row_layout(label=None, widest=None, tooltip=""):
    """A horizontal row, optionally starting with a right aligned label (no empty indent otherwise)."""
    lay = QtWidgets.QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ROW_SPACING)
    if label is not None:
        lay.addWidget(param_label(label, widest, tooltip))
    return lay


class FlowLayout(QtWidgets.QLayout):
    """Lays items out left to right and wraps to the next line when the width runs out."""

    def __init__(self, parent=None, hspacing=8, vspacing=4):
        super().__init__(parent)
        self._items = []
        self._h, self._v = hspacing, vspacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._layout(QtCore.QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = eff.x(), eff.y(), 0
        for it in self._items:
            if it.isEmpty():       # hidden widgets take no space
                continue
            sz = it.sizeHint()
            if x + sz.width() > eff.right() + 1 and line_h > 0:
                x = eff.x()
                y += line_h + self._v
                line_h = 0
            if not test_only:
                it.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), sz))
            x += sz.width() + self._h
            line_h = max(line_h, sz.height())
        return y + line_h - rect.y() + m.bottom()


def labeled(text, widget):
    """A small 'Label  [widget]' pair, as one unit for flow layouts."""
    box = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ROW_SPACING)
    lay.addWidget(QtWidgets.QLabel(text))
    lay.addWidget(widget)
    return box


# ------------------------------------------------------------------ dropdowns
DROPDOWN_STYLE = "native"  # "native" (themed QComboBox, sized to content) or "flat" (compact menu button)


class FlatCombo(QtWidgets.QToolButton):
    """Minimal dropdown: flat text + menu arrow, sized to its content. Mirrors the bits of the
    QComboBox API the panel uses."""
    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []     # (text, data)
        self._index = -1
        self.setAutoRaise(True)
        self.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self._menu = QtWidgets.QMenu(self)
        self.setMenu(self._menu)

    def addItem(self, text, data=None):
        idx = len(self._items)
        self._items.append((text, data))
        act = self._menu.addAction(text)
        act.triggered.connect(lambda _=False, i=idx: self.setCurrentIndex(i))
        if self._index < 0:
            self.setCurrentIndex(0)

    def addItems(self, texts):
        for t in texts:
            self.addItem(t)

    def count(self):
        return len(self._items)

    def currentIndex(self):
        return self._index

    def currentText(self):
        return self._items[self._index][0] if self._index >= 0 else ""

    def currentData(self):
        return self._items[self._index][1] if self._index >= 0 else None

    def setCurrentIndex(self, i):
        if not (0 <= i < len(self._items)) or i == self._index:
            return
        self._index = i
        self.setText(self._items[i][0])
        self.currentIndexChanged.emit(i)


def make_combo():
    if DROPDOWN_STYLE == "flat":
        return FlatCombo()
    return QtWidgets.QComboBox()     # plain themed combo box, default sizing (the original look)


class Ladder(QtWidgets.QWidget):
    """Houdini style value ladder shown while middle-mouse dragging a field/slider.

    Move the mouse vertically to pick a magnitude and horizontally to change the value in
    steps of that magnitude (so values can go far beyond the slider range).
    """
    MAGNITUDES = (100.0, 10.0, 1.0, 0.1, 0.01, 0.001)
    INT_MAGNITUDES = (1000.0, 100.0, 10.0, 1.0)      # for integer fields
    ROW_H = 20
    PX_PER_STEP = 10

    def __init__(self, magnitudes=None):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.MAGNITUDES = tuple(magnitudes or Ladder.MAGNITUDES)
        self.row = self.MAGNITUDES.index(1.0)
        self.resize(64, self.ROW_H * len(self.MAGNITUDES))

    def paintEvent(self, _e):
        pal = self.palette()
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), pal.color(QtGui.QPalette.ColorRole.Window))
        for i, m in enumerate(self.MAGNITUDES):
            r = QtCore.QRect(0, i * self.ROW_H, self.width(), self.ROW_H)
            if i == self.row:
                p.fillRect(r, pal.color(QtGui.QPalette.ColorRole.Highlight))
                p.setPen(pal.color(QtGui.QPalette.ColorRole.HighlightedText))
            else:
                p.setPen(pal.color(QtGui.QPalette.ColorRole.WindowText))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "%g" % m)
        p.setPen(pal.color(QtGui.QPalette.ColorRole.Mid))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))


class _LadderFilter(QtCore.QObject):
    """Event filter adding the middle-mouse ladder to a spin box (and its slider, if any).

    ``owner`` may provide ``dragStarted`` / ``dragFinished`` signals and a ``_laddering`` flag.
    """

    def __init__(self, owner, spin=None):
        super().__init__(owner)
        self.owner = owner
        self.spin = spin if spin is not None else owner.spin
        self.is_int = isinstance(self.spin, QtWidgets.QSpinBox)
        self.ladder = None
        self.start_value = 0.0
        self.x0 = 0.0
        self.y0 = 0.0
        self.start_row = 2

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QtCore.QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.MiddleButton:
            self._begin(e.globalPosition().toPoint() if hasattr(e, "globalPosition") else e.globalPos())
            return True
        if self.ladder is not None:
            if t == QtCore.QEvent.Type.MouseMove:
                self._move(e.globalPosition().toPoint() if hasattr(e, "globalPosition") else e.globalPos())
                return True
            if t == QtCore.QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.MiddleButton:
                self._end()
                return True
        return False

    def _begin(self, gpos):
        o = self.owner
        self.ladder = Ladder(Ladder.INT_MAGNITUDES if self.is_int else None)
        self.start_row = self.ladder.row
        self.start_value = self.spin.value()
        self.x0, self.y0 = gpos.x(), gpos.y()
        self.ladder.move(gpos.x() - self.ladder.width() // 2,
                         gpos.y() - self.ladder.ROW_H * self.start_row - self.ladder.ROW_H // 2)
        self.ladder.show()
        o._laddering = True
        if hasattr(o, "dragStarted"):
            o.dragStarted.emit()

    def _move(self, gpos):
        lad = self.ladder
        row = int(round((gpos.y() - self.y0) / lad.ROW_H)) + self.start_row
        row = max(0, min(len(lad.MAGNITUDES) - 1, row))
        if row != lad.row:
            # rebase so changing magnitude never makes the value jump
            self.start_value = self.spin.value()
            self.x0 = gpos.x()
            lad.row = row
            lad.update()
        steps = int((gpos.x() - self.x0) / lad.PX_PER_STEP)
        value = self.start_value + steps * lad.MAGNITUDES[lad.row]
        self.spin.setValue(int(round(value)) if self.is_int else value)   # emits the owner's valueChanged

    def _end(self):
        self.ladder.hide()
        self.ladder.deleteLater()
        self.ladder = None
        self.owner._laddering = False
        if hasattr(self.owner, "dragFinished"):
            self.owner.dragFinished.emit()


def add_ladder(spin, owner=None):
    """Give any QSpinBox / QDoubleSpinBox the middle-mouse value ladder."""
    owner = owner or spin
    f = _LadderFilter(owner, spin)
    spin.installEventFilter(f)
    spin.lineEdit().installEventFilter(f)
    spin.setToolTip(spin.toolTip() or "Middle-mouse drag for the value ladder")
    spin._ladder_filter = f
    return f


class ParmSlider(QtWidgets.QWidget):
    """Houdini style float parm: numeric field + slider (slider covers the soft range,
    the field accepts anything inside the hard range).

    ``valueChanged`` fires only for user edits. ``dragStarted``/``dragFinished`` bracket slider drags.
    """
    valueChanged = Signal(float)
    dragStarted = Signal()
    dragFinished = Signal()
    valueSet = Signal()      # emitted after programmatic setValue()

    STEPS = 1000

    def __init__(self, soft_min, soft_max, hard_min, hard_max, default=0.0, decimals=3, parent=None):
        super().__init__(parent)
        self._soft_min, self._soft_max = soft_min, soft_max
        self.default = default

        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setDecimals(decimals)
        self.spin.setRange(hard_min, hard_max)
        self.spin.setSingleStep(0.05)
        self.spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin.setKeyboardTracking(False)
        self.spin.setFixedWidth(72)

        self.slider = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.STEPS)

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(ROW_SPACING)
        lay.addWidget(self.spin)
        lay.addWidget(self.slider, 1)

        self._laddering = False
        self._ladder_filter = _LadderFilter(self)
        for w in (self.spin, self.spin.lineEdit(), self.slider):
            w.installEventFilter(self._ladder_filter)
        self.spin.setToolTip("Middle-mouse drag for the value ladder (go beyond the slider range)")

        self.spin.valueChanged.connect(self._on_spin)
        self.slider.valueChanged.connect(self._on_slider)
        self.slider.sliderPressed.connect(self.dragStarted)
        self.slider.sliderReleased.connect(self.dragFinished)
        self.setValue(default)

    # mapping ---------------------------------------------------------------
    def _to_slider(self, v):
        span = self._soft_max - self._soft_min
        t = (v - self._soft_min) / span if span else 0
        return int(round(max(0.0, min(1.0, t)) * self.STEPS))

    def _from_slider(self, i):
        return self._soft_min + (self._soft_max - self._soft_min) * i / self.STEPS

    def _on_spin(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(self._to_slider(v))
        self.slider.blockSignals(False)
        self.valueChanged.emit(v)

    def _on_slider(self, i):
        v = round(self._from_slider(i), self.spin.decimals())
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)
        self.valueChanged.emit(self.spin.value())

    # api -------------------------------------------------------------------
    def isDragging(self):
        return self.slider.isSliderDown() or self._laddering

    def value(self):
        return self.spin.value()

    def setValue(self, v):
        """Set programmatically (no signals)."""
        self.spin.blockSignals(True)
        self.slider.blockSignals(True)
        self.spin.setValue(v)
        self.slider.setValue(self._to_slider(self.spin.value()))
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)
        self.valueSet.emit()

    def reset(self):
        self.setValue(self.default)


class IntParmSlider(QtWidgets.QWidget):
    """Integer field + slider (no signals except valueChanged on user edits)."""
    valueChanged = Signal(int)

    def __init__(self, soft_min, soft_max, hard_min, hard_max, default=0, field_width=72, parent=None):
        super().__init__(parent)
        self.spin = QtWidgets.QSpinBox()
        self.spin.setRange(hard_min, hard_max)
        self.spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin.setKeyboardTracking(False)
        self.spin.setFixedWidth(field_width)
        self.slider = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(soft_min, soft_max)

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(ROW_SPACING)
        lay.addWidget(self.spin)
        lay.addWidget(self.slider, 1)

        self._laddering = False
        self._ladder_filter = _LadderFilter(self)
        for w in (self.spin, self.spin.lineEdit(), self.slider):
            w.installEventFilter(self._ladder_filter)
        self.spin.setToolTip("Middle-mouse drag for the value ladder (go beyond the slider range)")

        self.spin.valueChanged.connect(self._spin)
        self.slider.valueChanged.connect(self._slider)
        self.setValue(default)

    def _spin(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)
        self.valueChanged.emit(v)

    def _slider(self, v):
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)
        self.valueChanged.emit(v)

    def value(self):
        return self.spin.value()

    def setValue(self, v):
        self.spin.blockSignals(True)
        self.slider.blockSignals(True)
        self.spin.setValue(v)
        self.slider.setValue(v)
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)


class _AccordionHeader(QtWidgets.QWidget):
    """Accordion title: a tree-branch arrow (drawn by the active style, so it matches Houdini's
    own expanders) plus plain text. Deliberately not a button, so it doesn't look like one."""
    toggled = Signal(bool)

    def __init__(self, title, expanded):
        super().__init__()
        self._title = title
        self._expanded = expanded
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def isExpanded(self):
        return self._expanded

    def setExpanded(self, expanded):
        if expanded != self._expanded:
            self._expanded = expanded
            self.update()
            self.toggled.emit(expanded)

    def sizeHint(self):
        fm = self.fontMetrics()
        return QtCore.QSize(fm.horizontalAdvance(self._title) + 28, max(fm.height() + 6, 20))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.pos()):
            self.setExpanded(not self._expanded)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        role = QtGui.QPalette.ColorRole.BrightText if self._hover else QtGui.QPalette.ColorRole.WindowText
        col = pal.color(role)
        # small filled triangle (right = collapsed, down = expanded) in the theme's text colour
        cx, cy, r = 9.0, self.height() / 2.0, 3.5
        tri = QtGui.QPolygonF()
        pts = ((cx - r, cy - r), (cx + r, cy - r), (cx, cy + r)) if self._expanded else               ((cx - r * 0.8, cy - r), (cx - r * 0.8, cy + r), (cx + r, cy))
        for x, y in pts:
            tri.append(QtCore.QPointF(x, y))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(tri)
        p.setPen(col)
        p.drawText(QtCore.QRect(20, 0, self.width() - 20, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._title)


class CollapsibleSection(QtWidgets.QWidget):
    """Houdini style folder header (arrow + title) that shows/hides its content."""

    def __init__(self, title, collapsed=True, parent=None):
        super().__init__(parent)
        self.header = _AccordionHeader(title, not collapsed)
        self.content = QtWidgets.QWidget()
        self.content_layout = QtWidgets.QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 2, 0, 2)
        self.content_layout.setSpacing(4)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addWidget(self.content, 1)      # content takes any extra height

        self.header.toggled.connect(self.content.setVisible)
        self.content.setVisible(not collapsed)

    def isExpanded(self):
        return self.header.isExpanded()


class ParmGroup(QtWidgets.QFrame):
    """A titled panel (like the OUT / IN folders of the HDA)."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("mmGroup")
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 6)
        outer.setSpacing(4)
        # header row: the title with any buttons to the right of it
        self.header = QtWidgets.QHBoxLayout()
        self.header.setContentsMargins(0, 0, 0, 0)
        self.header.setSpacing(6)
        self.title = QtWidgets.QLabel(title)
        # same title width for OUT / IN / BOTH so their buttons line up
        self.title.setMinimumWidth(self.title.fontMetrics().horizontalAdvance("BOTH"))
        self.header.addWidget(self.title)
        self.header.addSpacing(8)
        self.header.addStretch(1)
        outer.addLayout(self.header)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(4)
        outer.addLayout(self.body)

    def add_header_widget(self, w):
        """Add a widget to the header, right of the title (before the trailing stretch)."""
        self.header.insertWidget(self.header.count() - 1, w)


def sample_selected_tab_color(parent):
    """The colour a selected tab has in the user's current Houdini theme.

    Not every themed colour is exposed through QPalette (Houdini sets many in its stylesheet), so
    we render a real selected QTabBar tab and take its dominant pixel colour.
    Returns None if sampling fails.
    """
    try:
        bar = QtWidgets.QTabBar(parent)
        bar.addTab("MM")
        bar.addTab("MM")
        bar.setCurrentIndex(0)
        bar.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        bar.ensurePolished()
        bar.resize(bar.sizeHint())
        bar.show()
        img = bar.grab(bar.tabRect(0)).toImage()
        bar.hide()
        bar.deleteLater()
        counts = {}
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() < 255:
                    continue
                key = c.rgb()
                counts[key] = counts.get(key, 0) + 1
        if not counts:
            return None
        return QtGui.QColor(max(counts, key=counts.get))
    except Exception:
        return None


def sample_slider_fill_color(parent):
    """The colour of the filled (left of the handle) part of a slider in the user's theme.

    Rendered from a real QSlider set to its maximum so the fill spans the whole groove; we sample
    the left part (away from the handle) and ignore the background colour. None on failure.
    """
    try:
        sl = QtWidgets.QSlider(Qt.Orientation.Horizontal, parent)
        sl.setRange(0, 100)
        sl.setValue(100)
        sl.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        sl.ensurePolished()
        sl.resize(160, max(sl.sizeHint().height(), 24))
        sl.show()
        img = sl.grab().toImage()
        sl.hide()
        sl.deleteLater()
        bg = img.pixelColor(0, 0).rgb()
        counts = {}
        for y in range(img.height()):
            for x in range(2, int(img.width() * 0.6)):
                c = img.pixelColor(x, y)
                if c.alpha() < 255 or c.rgb() == bg:
                    continue
                counts[c.rgb()] = counts.get(c.rgb(), 0) + 1
        if not counts:
            return None
        return QtGui.QColor(max(counts, key=counts.get))
    except Exception:
        return None
