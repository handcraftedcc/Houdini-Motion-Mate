"""MotionMate Qt panel (Easing Editor + Utility tabs), rebuilt from the HDA parameter UI."""
import traceback
from dataclasses import replace

import hou

from . import core
from . import selection as sel
from .curve_widget import CurveWidget
from .qt_compat import QtCore, QtGui, QtWidgets, Qt, Signal
from .widgets import (
    CollapsibleSection, FlowLayout, IntParmSlider, ParmGroup, ParmSlider, h_separator,
    icon_button, labeled, make_combo, param_label, row_layout, text_button, ROW_SPACING,
)


class ResponsiveEaseLayout(QtWidgets.QWidget):
    """Arranges preview / read-apply buttons / OUT / IN according to the available space:

    narrow (< SIDE_BY_SIDE wide)  : everything stacked under the curve
    medium                        : OUT and IN side by side under the curve
    short panel (and wide enough) : OUT / IN (and the buttons) move to the right of the curve
    very slim panel               : "strip": the preview and Settings auto-hide, BOTH runs across the
                                    full width with OUT and IN side by side underneath

    The "to the right" arrangement is chosen only when the content would not fit under the curve
    in the available height; with enough room everything stays underneath.
    """
    SIDE_BY_SIDE = 760      # min width for OUT and IN next to each other
    RIGHT_MIN = 700         # min width for the controls to sit right of the curve
    RESERVE = 40            # room kept for page margins and the status line
    HYST = 30               # px of hysteresis before leaving a mode again
    on_strip = staticmethod(lambda strip: None)    # called when the strip mode starts / ends
    extra_height = staticmethod(lambda: 0)   # extra height the panel needs below the easing area

    def __init__(self, preview, buttons, out, inn):
        super().__init__()
        self._items = (preview, buttons, out, inn)
        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(6)
        self._mode = None
        self._in_hidden = None
        self._avail_h = 10 ** 6          # viewport height, set by the panel
        self._arrange(0)

    def mode(self):
        return self._mode

    def set_available_height(self, h):
        if h != self._avail_h:
            self._avail_h = h
            self._arrange(self.width())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._arrange(e.size().width())

    def refresh(self):
        """Re-arrange after a child was shown/hidden (e.g. IN hidden by Tie Handles)."""
        self._arrange(self.width(), force=True)

    def _height_needed_under(self, side_by_side):
        p, b, o, i = self._items
        groups = [w.sizeHint().height() for w in (o, i) if not w.isHidden()]
        groups_h = (max(groups) if side_by_side else sum(groups)) if groups else 0
        return (p.minimumSizeHint().height() + b.sizeHint().height() + groups_h
                + 2 * self._grid.spacing() + self.RESERVE + self.extra_height())

    def strip_height(self):
        """Height of the slimmest layout: BOTH with OUT and IN side by side underneath."""
        p, b, o, i = self._items
        return (b.sizeHint().height() + max(o.sizeHint().height(), i.sizeHint().height())
                + self._grid.spacing())

    def _height_needed_stacked(self):
        # BOTH + OUT + IN stacked in one column (the controls column of the right-of-curve mode)
        p, b, o, i = self._items
        hs = [b.sizeHint().height()] + [w.sizeHint().height() for w in (o, i) if not w.isHidden()]
        return sum(hs) + (len(hs) - 1) * self._grid.spacing() + 8

    def _choose_mode(self, width):
        # Hysteresis: entering a mode needs the full threshold, leaving it only a HYST margin less,
        # so dragging a splitter across a threshold does not make the layout flip back and forth.
        prev = self._mode
        # very slim (the stacked controls don't even fit): hide the curve, controls side by side
        if width >= self.RIGHT_MIN and self._avail_h < self._height_needed_stacked() + (self.HYST if prev == 3 else 0):
            return 3
        side_t = self.SIDE_BY_SIDE - (self.HYST if prev in (1, 2) else 0)
        under_mode = 1 if width >= side_t else 0
        needed = self._height_needed_under(under_mode == 1)
        if prev == 2:
            right = width >= self.RIGHT_MIN - self.HYST and self._avail_h < needed + self.HYST
        else:
            right = width >= self.RIGHT_MIN and self._avail_h < needed
        return 2 if right else under_mode

    def _arrange(self, width, force=False):
        mode = self._choose_mode(width)
        in_hidden = self._items[3].isHidden()
        if mode == self._mode and in_hidden == self._in_hidden and not force:
            return
        self._mode, self._in_hidden = mode, in_hidden
        g = self._grid
        for w in self._items:
            g.removeWidget(w)
        for n in range(5):
            g.setColumnStretch(n, 0)
            g.setRowStretch(n, 0)
        p, b, o, i = self._items
        top = Qt.AlignmentFlag.AlignTop
        p.setVisible(mode != 3)
        self.on_strip(mode == 3)
        # spare height goes to the curve; if the preview is collapsed it goes to an empty bottom row
        spare_row = 0 if p.isExpanded() else 4
        if mode == 0:
            g.addWidget(p, 0, 0); g.addWidget(b, 1, 0)
            g.addWidget(o, 2, 0, top); g.addWidget(i, 3, 0, top)
            g.setColumnStretch(0, 1); g.setRowStretch(spare_row, 1)
        elif mode == 1:
            g.addWidget(p, 0, 0, 1, 2); g.addWidget(b, 1, 0, 1, 2)
            if in_hidden:   # OUT takes the full width when IN is hidden (Tie Handles)
                g.addWidget(o, 2, 0, 1, 2, top)
            else:
                g.addWidget(o, 2, 0, top); g.addWidget(i, 2, 1, top)
            g.setColumnStretch(0, 1); g.setColumnStretch(1, 1); g.setRowStretch(spare_row, 1)
        elif mode == 3:
            g.addWidget(b, 0, 0, 1, 2)
            if in_hidden:
                g.addWidget(o, 1, 0, 1, 2, top)
            else:
                g.addWidget(o, 1, 0, top); g.addWidget(i, 1, 1, top)
            g.setColumnStretch(0, 1); g.setColumnStretch(1, 1); g.setRowStretch(2, 1)
        else:
            collapsed = not p.isExpanded()
            # a collapsed preview is just its header: keep it small at the top left and give the
            # controls the whole width instead of leaving an empty curve-sized gap
            g.addWidget(p, 0, 0, 4, 1, top if collapsed else Qt.AlignmentFlag(0))
            g.addWidget(b, 0, 1, top); g.addWidget(o, 1, 1, top); g.addWidget(i, 2, 1, top)
            g.setColumnStretch(0, 0 if collapsed else 3); g.setColumnStretch(1, 1 if collapsed else 2)
            g.setRowStretch(3, 1)


class _ViewportWatcher(QtCore.QObject):
    """Reports a scroll area viewport's height to the easing layout."""

    def __init__(self, target, callback):
        super().__init__(target)
        self._cb = callback

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.Resize:
            self._cb(e.size().height())
        return False


class ResponsiveColumns(QtWidgets.QWidget):
    """Flows a list of group widgets into 1..MAX_COLS columns depending on the width.

    One column keeps the separator lines between the groups; several columns are filled top to
    bottom, column by column. The column count has hysteresis so it does not flicker at a threshold.
    """
    MAX_COLS = 3
    GAP = 22
    HYST = 30
    MIN_COL = 400

    def __init__(self, groups):
        super().__init__()
        self._groups = list(groups)
        self._extras = []           # column widgets and dividers of the current arrangement
        self._cols = None
        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(self.GAP)
        self._grid.setVerticalSpacing(8)
        self._arrange(0)

    def columns(self):
        return self._cols

    def _col_min(self):
        return max([self.MIN_COL] + [g.minimumSizeHint().width() for g in self._groups])

    def _choose(self, width):
        cm = self._col_min()
        n = max(1, min(self.MAX_COLS, len(self._groups), (width + self.GAP) // (cm + self.GAP)))
        cur = self._cols
        if cur and n < cur and width >= cur * cm + (cur - 1) * self.GAP - self.HYST:
            n = cur
        return n

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._arrange(e.size().width())

    def _arrange(self, width):
        n = self._choose(width)
        if n == self._cols:
            return
        self._cols = n
        g = self._grid
        for w in self._groups:
            w.setParent(self)               # detach from the old column widgets
        for w in self._extras:
            g.removeWidget(w)
            w.deleteLater()
        self._extras = []
        for c in range(2 * self.MAX_COLS):
            g.setColumnStretch(c, 0)
        per = -(-len(self._groups) // n)          # ceil: groups per column
        for c in range(n):
            col = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(col)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            for i, w in enumerate(self._groups[c * per:(c + 1) * per]):
                if i:
                    lay.addWidget(h_separator())
                lay.addWidget(w)
            lay.addStretch(1)
            if c:                           # vertical divider between columns
                line = QtWidgets.QFrame()
                line.setFrameShape(QtWidgets.QFrame.Shape.VLine)
                line.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
                g.addWidget(line, 0, 2 * c - 1)
                self._extras.append(line)
            g.addWidget(col, 0, 2 * c)
            g.setColumnStretch(2 * c, 1)
            self._extras.append(col)
        for w in self._groups:
            w.show()


class EaseControls:
    """The widgets for one handle side (OUT or IN)."""

    def __init__(self, panel, title, mode):
        self.mode = mode
        self.group = ParmGroup(title)
        self.panel = panel

        self.read_btn = text_button("Read")
        self.apply_btn = text_button("Apply")
        self.reset_btn = text_button("Reset")
        for b in (self.read_btn, self.apply_btn, self.reset_btn):
            self.group.add_header_widget(b)
        self.button_row = self.group.header

        self.accel = ParmSlider(0.0, 1.0, 0.0, 1000.0, core.DEFAULT_ACCEL)
        self.slope = ParmSlider(-core.MAX_REL_SLOPE, core.MAX_REL_SLOPE, -2.0, 2.0, core.DEFAULT_SLOPE)
        self.accel_reset = icon_button("BUTTONS_undo", "↺", "Reset to default")
        self.slope_reset = icon_button("BUTTONS_undo", "↺", "Reset to default")
        self.straight = icon_button("BUTTONS_curve_segment_makestraight", "/", "Set slope straight (1)")

        ra = row_layout("Accel", widest="Accel", tooltip="Relative Acceleration (handle length relative to the segment)")
        ra.addWidget(self.accel, 1)
        ra.addWidget(self.accel_reset)
        self.group.body.addLayout(ra)

        rs = row_layout("Slope", widest="Accel", tooltip="Relative Slope (handle angle relative to the straight line between keys)")
        rs.addWidget(self.slope, 1)
        rs.addWidget(self.straight)
        rs.addWidget(self.slope_reset)
        self.group.body.addLayout(rs)

        # ---- wiring
        self.read_btn.clicked.connect(lambda: panel.read(mode))
        self.apply_btn.clicked.connect(lambda: panel.apply(mode))
        self.reset_btn.clicked.connect(self.reset_both)
        self.accel_reset.clicked.connect(lambda: (self.accel.reset(), panel.apply(mode)))
        self.slope_reset.clicked.connect(lambda: (self.slope.reset(), panel.apply(mode)))
        self.straight.clicked.connect(lambda: (self.slope.setValue(1.0), panel.apply(mode)))
        for p in (self.accel, self.slope):
            p.valueSet.connect(panel._sync_curve)
            p.valueChanged.connect(lambda _v: panel._sync_curve())
            p.valueChanged.connect(lambda _v, p=p: panel.on_slider_changed(mode, p))
            p.dragStarted.connect(lambda: panel.begin_drag())
            p.dragFinished.connect(lambda: panel.end_drag(mode))

    def reset_both(self):
        self.accel.reset()
        self.slope.reset()

    def set_values(self, rel_slope, accel):
        self.slope.setValue(rel_slope)
        self.accel.setValue(accel)

    def set_param_enabled(self, enabled):
        for w in (self.accel, self.slope, self.accel_reset, self.slope_reset, self.straight):
            w.setEnabled(enabled)


class MotionMatePanel(QtWidgets.QWidget):
    reloadRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MotionMatePanel")
        self._picked_editor = None
        self._drag_snapshot = None
        self._busy = False

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_easing_tab(), "Easing Editor")
        self.tabs.addTab(self._build_utility_tab(), "Utility")
        # "sandwich" menu button, inline with the tabs, at the top right: opens the settings popup
        self.menu_btn = text_button("≡", "Settings")
        self.menu_btn.setObjectName("mmMenuButton")
        # the "sandwich" is drawn (three bars, in the button's own text colour), so its size doesn't
        # depend on a font having the glyph or on the stylesheet's font size
        self.menu_btn.setText("")
        self.menu_btn.setIcon(self._sandwich_icon(self.menu_btn.palette().color(
            QtGui.QPalette.ColorRole.ButtonText), 13, 16))
        self.menu_btn.setIconSize(QtCore.QSize(13, 16))
        self.menu_btn.setFixedWidth(13 + 12)         # slim: icon + 6px each side
        self.menu_btn.clicked.connect(self.show_settings)
        # the corner widget is a small holder with margins, so the button can never touch (and get
        # clipped by) the edge of the tab area
        holder = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(holder)
        hl.setContentsMargins(6, 2, 8, 2)
        hl.setSpacing(0)
        hl.addWidget(self.menu_btn)
        self._menu_holder = holder
        # keep the button's right edge lined up with the content below (follows the scrollbar)
        self._align_watcher = _ViewportWatcher(self, lambda _h: self._align_menu_button())
        for i in range(self.tabs.count()):
            self.tabs.widget(i).viewport().installEventFilter(self._align_watcher)
        self.tabs.currentChanged.connect(lambda _i: self._align_menu_button())
        self.tabs.setCornerWidget(self._menu_holder, Qt.Corner.TopRightCorner)

        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("mmStatus")
        self.status.setWordWrap(True)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.status)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(750)
        self._timer.timeout.connect(self.refresh_status)

        self._update_tie_visibility()
        self._update_source_visibility()
        self._sync_curve()
        self.refresh_status()

    @staticmethod
    def _sandwich_icon(color, width, height):
        ratio = 2
        pm = QtGui.QPixmap(width * ratio, height * ratio)
        pm.fill(Qt.GlobalColor.transparent)
        pa = QtGui.QPainter(pm)
        pa.setPen(Qt.PenStyle.NoPen)
        pa.setBrush(color)
        bar_h, gap = 1 * ratio, 3 * ratio       # thin 1px bars on whole logical pixels
        total = 3 * bar_h + 2 * gap
        y = ((height * ratio - total) // (2 * ratio)) * ratio
        for _ in range(3):
            pa.drawRect(QtCore.QRectF(1 * ratio, y, (width - 2) * ratio, bar_h))
            y += bar_h + gap
        pa.end()
        pm.setDevicePixelRatio(ratio)
        return QtGui.QIcon(pm)

    PAGE_MARGIN = 6          # right margin of the page inside each tab's scroll area

    def _align_menu_button(self):
        sa = self.tabs.currentWidget()
        if not isinstance(sa, QtWidgets.QScrollArea):
            return
        gap = sa.width() - sa.viewport().width()          # scrollbar + frame on the right
        m = self._menu_holder.layout().contentsMargins()
        right = max(0, gap) + self.PAGE_MARGIN
        if m.right() != right:
            self._menu_holder.layout().setContentsMargins(m.left(), m.top(), right, m.bottom())

    def show_settings(self):
        pop = self.settings_popup
        pop.adjustSize()
        # right edge of the popup lines up with the button
        pop.move(self.menu_btn.mapToGlobal(QtCore.QPoint(self.menu_btn.width() - pop.width(), self.menu_btn.height() + 2)))
        pop.show()

    def _update_min_height(self):
        lay = self._easing_scroll.widget().layout()
        m = lay.contentsMargins()
        self._easing_scroll.setMinimumHeight(
            self.ease_layout.strip_height() + m.top() + m.bottom() + 2 * self._easing_scroll.frameWidth())

    # ------------------------------------------------------------ show/hide
    def showEvent(self, e):
        super().showEvent(e)
        self._update_min_height()
        self._align_menu_button()
        self._timer.start()
        self.refresh_status()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    # ---------------------------------------------------------- easing tab
    def _build_easing_tab(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        # Easing preview placeholder (live, draggable curve widget comes later)
        self.preview = CollapsibleSection("Curve Editor", collapsed=False)
        self.curve = CurveWidget()
        self.curve.setMinimumHeight(230)
        self.curve.handleChanged.connect(self._on_curve_handle)
        self.curve.dragStarted.connect(lambda side: self.begin_drag())
        self.curve.dragFinished.connect(lambda side: self.end_drag(side))
        self.preview.content_layout.addWidget(self.curve, 1)

        both_w = ParmGroup("BOTH")
        self.read_both = text_button("Read")
        self.apply_both = text_button("Apply")
        both_w.add_header_widget(self.read_both)
        both_w.add_header_widget(self.apply_both)
        self.reset_both_btn = text_button("Reset")
        both_w.add_header_widget(self.reset_both_btn)
        both_w.body.setSpacing(0)
        self.read_both.clicked.connect(lambda: self.read_values((0, 1)))
        self.apply_both.clicked.connect(lambda: self.apply_both_sides())
        self.reset_both_btn.clicked.connect(lambda: (self.out.reset_both(), self.inn.reset_both()))

        self.out = EaseControls(self, "OUT", 0)
        self.inn = EaseControls(self, "IN", 1)
        self.ease_layout = ResponsiveEaseLayout(self.preview, both_w, self.out.group, self.inn.group)
        lay.addWidget(self.ease_layout, 1)       # the easing area (curve) takes the spare height

        # tie toggles sit next to the OUT Read / Apply / Reset buttons
        self.tie_handles = QtWidgets.QCheckBox("Tie Handles")
        self.tie_values = QtWidgets.QCheckBox("Tie Values")
        br = self.out.button_row
        n = br.count() - 1                      # index of the trailing stretch
        br.insertSpacing(n, 12)
        br.insertWidget(n + 1, self.tie_handles)
        br.insertWidget(n + 2, self.tie_values)
        self.tie_handles.toggled.connect(self._update_tie_visibility)
        self.tie_values.toggled.connect(self._update_tie_visibility)

        # settings live in a popup opened from the menu button next to the tabs
        self.settings_popup = QtWidgets.QFrame(self, Qt.WindowType.Popup)
        self.settings_popup.setObjectName("mmSettingsPopup")
        self.settings_popup.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.settings_popup.setAutoFillBackground(True)
        self.settings_popup.setMinimumWidth(440)
        sl = QtWidgets.QVBoxLayout(self.settings_popup)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(6)

        self.create_panel_btn = text_button("Create MotionMate Editor Panel",
                                            "Floating panel: Animation Editor + MotionMate")
        self.create_panel_btn.clicked.connect(self.create_editor_panel)

        self.source = make_combo()
        self.source.addItems(sel.SOURCE_LABELS)
        self.source.setToolTip(
            "Auto: selected keys in any open Animation Editor, else the playbar.\n"
            "Animation Editor: only Animation Editors (optionally one picked tab).\n"
            "Playbar: only keys selected in the playbar.")
        self.pick_btn = text_button("Pick Animation Tab",
                                    "Lock to one Animation Editor tab (optional)")
        self.end_case = make_combo()
        self.end_case.addItems(["Ignore", "Continue", "Mirror"])
        self.outer = make_combo()
        self.outer.addItems(["Include", "Ignore", "IgnoreIf2"])
        self.outer.setCurrentIndex(core.OUTER_IGNORE_IF_2)   # default: IgnoreIf2

        # rows (with divider lines): End Case + Outer Handles | Selection Source
        r = QtWidgets.QHBoxLayout()
        r.setContentsMargins(0, 0, 0, 0)
        r.setSpacing(14)
        r.addWidget(labeled("End Case", self.end_case))
        r.addWidget(labeled("Outer Handles", self.outer))
        r.addStretch(1)
        sl.addLayout(r)
        sl.addWidget(h_separator())

        r = row_layout("Selection Source")
        r.addWidget(self.source, 1)
        r.addWidget(self.pick_btn)
        sl.addLayout(r)
        sl.addWidget(h_separator())
        self.source.currentIndexChanged.connect(self._update_source_visibility)
        self.source.currentIndexChanged.connect(lambda _i: self.refresh_status())
        self.pick_btn.clicked.connect(self.pick_editor)

        # developer convenience: rebuild the UI after editing the code
        self.reload_btn = text_button("Reload UI", "Re-import the MotionMate python code and rebuild this panel")
        self.reload_btn.clicked.connect(self.reloadRequested.emit)
        r = row_layout()
        r.addWidget(self.create_panel_btn)
        r.addWidget(self.reload_btn)
        r.addStretch(1)
        sl.addLayout(r)
        self.preview.header.toggled.connect(lambda _e: self.ease_layout.refresh())

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        self._easing_scroll = scroll
        # the panel can't get slimmer than BOTH + OUT | IN side by side (the strip layout)
        self._update_min_height()
        # the "under vs. right of the curve" choice depends on the visible height
        self._vp_watcher = _ViewportWatcher(scroll, self.ease_layout.set_available_height)
        scroll.viewport().installEventFilter(self._vp_watcher)
        return scroll

    # --------------------------------------------------------- utility tab
    def _build_utility_tab(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(8)
        groups = []

        def add(layout):
            w = QtWidgets.QWidget()
            layout.setContentsMargins(0, 0, 0, 0)
            w.setLayout(layout)
            groups.append(w)

        # keyframe type
        self.type_combo = make_combo()
        for value, label in core.KEYFRAME_TYPES:
            self.type_combo.addItem(label, value)
        b = text_button("Set Keyframe Type")
        b.clicked.connect(lambda: self.run_util("Set Keyframe Type", self._op_set_type))
        r = row_layout()
        r.addWidget(b)
        r.addWidget(self.type_combo, 1)
        add(r)

        # misc buttons
        r = FlowLayout(hspacing=6, vspacing=6)
        for label, fn, name in (
            ("Copy Keyframes to Playhead", lambda kd, s: core.copy_keyframes_to_playhead(kd), "Copy Keyframes to Playhead"),
            ("Time Reverse Keyframes", lambda kd, s: core.time_reverse_keyframes(kd), "Time Reverse Keyframes"),
            ("Value Reverse Keyframes", lambda kd, s: core.value_reverse_keyframes(kd), "Value Reverse Keyframes"),
        ):
            btn = text_button(label)
            btn.clicked.connect(lambda _=False, fn=fn, name=name: self.run_util(name, fn))
            r.addWidget(btn)
        add(r)
        pb = text_button("Print Keyframes")
        pb.clicked.connect(self.print_keyframes)
        r.addWidget(pb)

        # match animation: copy relative easing from a master channel, paste onto others
        self.copy_ease_btn = text_button(
            "Copy Easing",
            "Copy the RELATIVE slope and acceleration of every selected key (first channel).\n"
            "Not the values or timing - only the easing between the keys.")
        self.paste_ease_btn = text_button(
            "Paste Easing",
            "Apply the copied easing to the selected keys of every channel, key by key.\n"
            "Extra keys are left alone; missing keys are skipped.")
        self.copy_ease_btn.clicked.connect(self.copy_easing)
        self.paste_ease_btn.clicked.connect(self.paste_easing)
        r = row_layout()
        r.addWidget(self.copy_ease_btn)
        r.addWidget(self.paste_ease_btn)
        r.addStretch(1)
        add(r)

        # loop
        self.loop_count = IntParmSlider(1, 10, 1, 1000, 1, field_width=64)
        self.loop_offset = IntParmSlider(0, 24, 0, 100000, 0, field_width=64)
        self.loop_mode = make_combo()
        self.loop_mode.addItems(["Simple", "Continue", "PingPong (Time Reverse)",
                                 "Back And Forth (Value Reverse)"])
        lb = text_button("Loop Keyframes")
        lb.clicked.connect(lambda: self.run_util("Loop Keyframes", lambda kd, s: core.loop_keyframes(kd, s)))
        r = row_layout()
        r.addWidget(lb)
        r.addWidget(QtWidgets.QLabel("Count"))
        r.addWidget(self.loop_count, 1)
        r.addWidget(QtWidgets.QLabel("Offset"))
        r.addWidget(self.loop_offset, 1)
        r.addWidget(QtWidgets.QLabel("Mode"))
        r.addWidget(self.loop_mode)
        add(r)

        # frame offset
        self.frame_offset = IntParmSlider(-24, 24, -100000, 100000, 0, field_width=64)
        fb = text_button("Frame Offset")
        fb.clicked.connect(lambda: self.run_util("Frame Offset", lambda kd, s: core.frame_offset_keyframes(kd, s)))
        r = row_layout()
        r.addWidget(fb)
        r.addWidget(self.frame_offset, 1)
        add(r)

        # align values
        r = row_layout("Align Values")
        for svg, tip, m in (("Align_Vert_Top.svg", "Align values to top", 0),
                            ("Align_Vert_Center.svg", "Align values to center", 1),
                            ("Align_Vert_Bottom.svg", "Align values to bottom", 2)):
            btn = icon_button(svg=svg, tooltip=tip, fallback=tip[-6:])
            btn.clicked.connect(lambda _=False, m=m: self.run_util(
                "Align Values", lambda kd, s: core.value_align_keyframes(kd, m)))
            r.addWidget(btn)
        r.addStretch(1)
        add(r)

        # align keyframes
        r = row_layout("Align Keyframes")
        for svg, tip, m in (("Align_Horiz_Left.svg", "Align keyframes left", 0),
                            ("Align_Horiz_Middle.svg", "Align keyframes center", 1),
                            ("Align_Horiz_Right.svg", "Align keyframes right", 2)):
            btn = icon_button(svg=svg, tooltip=tip, fallback=tip[-5:])
            btn.clicked.connect(lambda _=False, m=m: self.run_util(
                "Align Keyframes", lambda kd, s: core.time_align_keyframes(kd, m)))
            r.addWidget(btn)
        d = icon_button(svg="Distribute_Horiz.svg", tooltip="Distribute keyframes evenly", fallback="dist")
        d.clicked.connect(lambda: self.run_util("Distribute Keyframes",
                                                lambda kd, s: core.time_distribute_keyframes(kd)))
        r.addWidget(d)
        r.addStretch(1)
        add(r)
        self.util_columns = ResponsiveColumns(groups)
        lay.addWidget(self.util_columns)
        lay.addStretch(1)

        # scrollable, so the page never forces a minimum height on the panel
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------ settings
    def settings(self):
        return core.Settings(
            accel_out=self.out.accel.value(), slope_out=self.out.slope.value(),
            accel_in=self.inn.accel.value(), slope_in=self.inn.slope.value(),
            tie_handles=self.tie_handles.isChecked(), tie_values=self.tie_values.isChecked(),
            end_case=self.end_case.currentIndex(), outer_handles=self.outer.currentIndex(),
            keyframe_type=self.type_combo.currentData(),
            loop_count=self.loop_count.value(), loop_offset=self.loop_offset.value(),
            loop_mode=self.loop_mode.currentIndex(), frame_offset=self.frame_offset.value(),
        )

    def _update_tie_visibility(self, *_):
        th = self.tie_handles.isChecked()
        tv = self.tie_values.isChecked()
        self.inn.group.setVisible(not th)
        if hasattr(self, "ease_layout"):
            self.ease_layout.refresh()
        self.tie_values.setVisible(not th)
        self.inn.set_param_enabled(not tv)
        self._sync_curve()

    def _update_source_visibility(self, *_):
        self.pick_btn.setVisible(self.source.currentIndex() == sel.SOURCE_EDITOR)

    # --------------------------------------------------------------- curve
    def _sync_curve(self, *_):
        if not hasattr(self, "curve"):
            return
        self.curve.setState(
            (self.out.slope.value(), self.out.accel.value()),
            (self.inn.slope.value(), self.inn.accel.value()),
            self.tie_handles.isChecked() or self.tie_values.isChecked())

    def _on_curve_handle(self, side, rel_slope, accel):
        ctl = self.out if side == 0 else self.inn
        ctl.set_values(rel_slope, accel)       # clamps to the field ranges
        self.apply(side, drag=True)

    # ----------------------------------------------------------- selection
    def get_selection(self):
        return sel.find_selection(self.source.currentIndex(), self._picked_editor)

    def refresh_status(self, message=None):
        if message is not None:
            self.status.setText(message)
            return
        try:
            self.status.setText(self.get_selection().describe())
        except Exception as e:  # never let the poll timer spam errors
            self.status.setText("Selection error: %s" % e)

    def pick_editor(self):
        editors = sel.channel_editors()
        if not editors:
            hou.ui.displayMessage("No Animation Editor panes found.")
            return
        names = [e.name() for e in editors]
        if len(names) == 1:
            self._picked_editor = names[0]
        else:
            choice = hou.ui.selectFromList(names, exclusive=True, title="Select Animation Editor",
                                           message="Select the Animation Editor to use")
            if not choice:
                return
            self._picked_editor = names[choice[0]]
        self.pick_btn.setText("Tab: %s" % self._picked_editor)
        self.refresh_status()

    # ----------------------------------------------------------- operations
    def _run(self, label, fn, undo=True):
        """Run fn inside an undo group, reporting errors in the status bar."""
        if self._busy:
            return None
        self._busy = True
        try:
            if undo:
                with hou.undos.group("MotionMate: " + label):
                    return fn()
            return fn()
        except Exception as e:
            traceback.print_exc()
            self.refresh_status("%s failed: %s" % (label, e))
        finally:
            self._busy = False
        return None

    def _kd(self):
        return self.get_selection().keyframes

    def run_util(self, label, fn):
        s = self.settings()

        def go():
            selection = self.get_selection()
            if not selection:
                self.refresh_status("No keyframes selected")
                return
            fn(selection.keyframes, s)
            self.refresh_status("%s: %s" % (label, selection.describe()))
        self._run(label, go)

    def _op_set_type(self, kd, s):
        core.set_keyframe_type(kd, s)

    def print_keyframes(self):
        for line in core.describe_keyframes(self._kd()):
            print(line)

    # ---- match animation
    def copy_easing(self):
        def go():
            selection = self.get_selection()
            if not selection:
                self.refresh_status("Copy Easing: no keyframes selected")
                return
            tmpl = core.read_easing(selection.keyframes, self.settings())
            if not tmpl:
                self.refresh_status("Copy Easing: nothing to copy")
                return
            import motionmate
            motionmate.clipboard["easing"] = tmpl
            extra = ""
            if selection.channel_count > 1:
                extra = " (first of %d channels)" % selection.channel_count
            self.refresh_status("Copied easing of %d keys from %s%s"
                                % (len(tmpl["keys"]), tmpl["channel"], extra))
        self._run("Copy Easing", go, undo=False)

    def paste_easing(self):
        import motionmate
        tmpl = motionmate.clipboard.get("easing")
        if not tmpl:
            self.refresh_status("Paste Easing: nothing copied yet")
            return

        def go():
            selection = self.get_selection()
            if not selection:
                self.refresh_status("Paste Easing: no keyframes selected")
                return
            core.paste_easing(self._kd, tmpl, self.settings())
            self.refresh_status("Pasted easing (%d keys) onto %s" % (len(tmpl["keys"]), selection.describe()))
        self._run("Paste Easing", go)

    # ---- easing
    def choose_channel(self, parms):
        """Ask which channel to read from. Returns the chosen parm or None (cancelled)."""
        names = [p.path() for p in parms]
        choice = hou.ui.selectFromList(names, exclusive=True, title="Read Values",
                                       message="Several channels are selected.\n"
                                               "Which channel should the values be read from?")
        return parms[choice[0]] if choice else None

    def read(self, mode):
        self.read_values((mode,))

    def read_values(self, modes):
        """Read OUT and/or IN (modes 0/1) from one channel, honouring End Case / Outer Handles."""
        def go():
            selection = self.get_selection()
            if not selection:
                self.refresh_status("No keyframes selected")
                return
            chans = [(p, k) for p, k in selection.keyframes.items() if k]
            if len(chans) > 1:
                parm = self.choose_channel([p for p, _k in chans])
                if parm is None:
                    return
            else:
                parm = chans[0][0]
            keyframes = selection.keyframes[parm]
            s = self.settings()
            got = False
            for mode in modes:
                res = core.read_channel(parm, keyframes, s, mode)
                if res is None:
                    continue
                (self.out if mode == 0 else self.inn).set_values(*res)
                got = True
            if not got:
                self.refresh_status("Nothing to read (needs a neighbouring key)")
        self._run("Read", go, undo=False)

    def _apply_now(self, mode):
        s = self.settings()
        if mode == 0:
            used = core.apply_out_and_tied_in(self._kd, s)
            if used.tie_values and not used.tie_handles:
                self.inn.set_values(used.slope_in, used.accel_in)
        else:
            core.modify_keyframes(self._kd(), s, 1)

    def apply(self, mode, drag=False):
        def go():
            if not self.get_selection():
                self.refresh_status("No keyframes selected")
                return
            self._apply_now(mode)
        if drag:
            with hou.undos.disabler():
                self._run("Apply", go, undo=False)
        else:
            self._run("Apply " + ("OUT" if mode == 0 else "IN"), go)

    def apply_both_sides(self):
        def go():
            if not self.get_selection():
                self.refresh_status("No keyframes selected")
                return
            self._apply_now(0)
            if not self.tie_handles.isChecked():
                self._apply_now(1)
        self._run("Apply Values", go)

    # drag handling: one undo step per slider drag
    def begin_drag(self):
        self.curve.holdView(True)
        try:
            selection = self.get_selection()
            self._drag_snapshot = {p: p.keyframes() for p in selection.keyframes}
        except Exception:
            self._drag_snapshot = None

    def on_slider_changed(self, mode, widget):
        self.apply(mode, drag=widget.isDragging())

    def end_drag(self, mode):
        self.curve.holdView(False)
        snap, self._drag_snapshot = self._drag_snapshot, None
        if snap:
            try:
                with hou.undos.disabler():
                    for parm, keys in snap.items():
                        parm.setKeyframes(keys)
            except Exception:
                traceback.print_exc()
        self.apply(mode)

    # ------------------------------------------------------ editor panel
    def create_editor_panel(self):
        desktop = hou.ui.curDesktop()
        floating = desktop.createFloatingPanel(hou.paneTabType.ChannelEditor, size=(1000, 1000))
        floating.setName("MotionMate")
        top = floating.panes()[0]
        bottom = top.splitVertically()
        tab = bottom.currentTab().setType(hou.paneTabType.PythonPanel)
        iface = hou.pypanel.interfaceByName("motionmate")
        if iface:
            tab.setActiveInterface(iface)
        try:
            top.setSplitFraction(0.65)
        except Exception:
            pass
        self.source.setCurrentIndex(sel.SOURCE_AUTO)


