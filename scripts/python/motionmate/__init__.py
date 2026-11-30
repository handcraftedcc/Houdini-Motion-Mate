"""MotionMate - keyframe easing / utility tools as a Houdini Python Panel."""
import importlib

# survives "Reload UI" (this package module itself is not reloaded)
clipboard = {}

_MODULES = ("core", "selection", "widgets", "curve_widget", "panel")


def reload_modules():
    """Re-import every MotionMate module (dependency order) so code edits are picked up."""
    import sys
    for name in _MODULES:
        mod = sys.modules.get(__name__ + "." + name)
        if mod is not None:
            importlib.reload(mod)
        else:
            importlib.import_module("." + name, __name__)


def create_panel():
    """Factory used by the .pypanel interface. Returns a host widget that can rebuild itself."""
    from .qt_compat import QtWidgets

    class Host(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            self._lay = QtWidgets.QVBoxLayout(self)
            self._lay.setContentsMargins(0, 0, 0, 0)
            self.panel = None
            self.rebuild(reload=False)

        def rebuild(self, reload=True):
            tab = 0
            if self.panel is not None:
                tab = self.panel.tabs.currentIndex()
                self._lay.removeWidget(self.panel)
                self.panel.setParent(None)
                self.panel.deleteLater()
            if reload:
                reload_modules()
            from . import panel as panel_mod
            self.panel = panel_mod.MotionMatePanel()
            self.panel.tabs.setCurrentIndex(tab)
            self.panel.reloadRequested.connect(self._queue_rebuild)
            self._lay.addWidget(self.panel)

        def _queue_rebuild(self):
            from .qt_compat import QtCore
            QtCore.QTimer.singleShot(0, self.rebuild)   # let the button's click finish first

    return Host()
