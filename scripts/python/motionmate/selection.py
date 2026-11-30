"""Finding the keyframes the user has selected.

Unlike the HDA we are not locked to one Animation Editor. In "Auto" mode we look at
every open Animation (Channel) Editor and use the ones that have a selection; if none
do, we fall back to the keyframes selected in the playbar.
"""
from dataclasses import dataclass, field

import hou

SOURCE_AUTO, SOURCE_EDITOR, SOURCE_PLAYBAR = 0, 1, 2
SOURCE_LABELS = ("Auto", "Animation Editor", "Playbar")


@dataclass
class Selection:
    keyframes: dict = field(default_factory=dict)   # {hou.Parm: tuple(hou.Keyframe)}
    source: str = ""                                # human readable origin

    @property
    def channel_count(self):
        return len(self.keyframes)

    @property
    def key_count(self):
        return sum(len(k) for k in self.keyframes.values())

    def __bool__(self):
        return self.key_count > 0

    def describe(self):
        if not self:
            return "No keyframes selected"
        ch = "channel" if self.channel_count == 1 else "channels"
        k = "key" if self.key_count == 1 else "keys"
        return "%d %s on %d %s  (%s)" % (self.key_count, k, self.channel_count, ch, self.source)


def channel_editors():
    """All open Animation Editor pane tabs (docked or floating)."""
    try:
        return [t for t in hou.ui.paneTabs() if t.type() == hou.paneTabType.ChannelEditor]
    except Exception:
        return []


def get_pane_tab_by_name(name):
    for tab in channel_editors():
        if tab.name() == name:
            return tab
    return None


def _editor_selection(tab):
    try:
        return tab.graph().selectedKeyframes() or {}
    except Exception:
        return {}


def _playbar_selection():
    try:
        return hou.playbar.selectedKeyframes() or {}
    except Exception:
        return {}


def _merge(dicts):
    """Merge several {parm: keyframes} dicts, de-duplicating by (parm path, frame)."""
    parms = {}
    frames = {}
    for d in dicts:
        for parm, kfs in d.items():
            path = parm.path()
            parms.setdefault(path, parm)
            seen = frames.setdefault(path, {})
            for kf in kfs:
                seen.setdefault(kf.frame(), kf)
    return {
        parms[p]: tuple(kf for _, kf in sorted(seen.items()))
        for p, seen in frames.items() if seen
    }


def _is_visible(tab):
    try:
        return tab.isCurrentTab()
    except Exception:
        return True


def find_selection(source=SOURCE_AUTO, picked_editor=None):
    """Return a Selection for the requested source mode."""
    if source in (SOURCE_AUTO, SOURCE_EDITOR):
        tabs = channel_editors()
        if source == SOURCE_EDITOR and picked_editor:
            tabs = [t for t in tabs if t.name() == picked_editor] or tabs
        # current (visible) tabs first so the front-most editor is preferred in reporting
        tabs.sort(key=lambda t: not _is_visible(t))
        hits = [(t, _editor_selection(t)) for t in tabs]
        hits = [(t, d) for t, d in hits if d]
        if hits:
            names = ", ".join(t.name() for t, _ in hits)
            return Selection(_merge(d for _, d in hits), "Animation Editor: " + names)
        if source == SOURCE_EDITOR:
            return Selection({}, "Animation Editor")

    pb = _playbar_selection()
    if pb:
        return Selection(_merge([pb]), "Playbar")
    return Selection({}, "")
