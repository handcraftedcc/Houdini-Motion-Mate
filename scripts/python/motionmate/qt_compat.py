"""Qt import shim. Houdini 20.5 ships PySide2, Houdini 21+ ships PySide6."""
try:
    from PySide6 import QtCore, QtGui, QtWidgets
    PYSIDE_VERSION = 6
except ImportError:  # pragma: no cover - older Houdini
    from PySide2 import QtCore, QtGui, QtWidgets
    PYSIDE_VERSION = 2

Qt = QtCore.Qt
Signal = QtCore.Signal
Slot = QtCore.Slot

__all__ = ["QtCore", "QtGui", "QtWidgets", "Qt", "Signal", "Slot", "PYSIDE_VERSION"]
