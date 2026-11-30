"""MotionMate keyframe logic.

Port of the MotionMate HDA python module (see reference/hda_pythonmodule.py) with
the HDA node/parm access removed: every operation takes a keyframes dict
(``{hou.Parm: (hou.Keyframe, ...)}``) plus a plain ``Settings`` object.

This module only depends on ``hou`` - no Qt - so it can be unit tested in hython.
"""
import math
from dataclasses import dataclass, replace

import hou

DEFAULT_ACCEL = 0.333
DEFAULT_SLOPE = 0.0
MAX_REL_SLOPE = 1.999   # relative slope is clamped just under 2 (2 itself would be a vertical handle)

# End case / outer handle menu values (match the HDA menus)
END_IGNORE, END_CONTINUE, END_MIRROR = 0, 1, 2
OUTER_INCLUDE, OUTER_IGNORE, OUTER_IGNORE_IF_2 = 0, 1, 2

KEYFRAME_TYPES = (
    ("bezier()", "bezier"),
    ("constant()", "constant"),
    ("cubic()", "cubic"),
    ("spline()", "spline"),
    ("bezierauto", "auto bezier (BREAKS THINGS)"),
)


@dataclass
class Settings:
    accel_out: float = DEFAULT_ACCEL
    slope_out: float = DEFAULT_SLOPE
    accel_in: float = DEFAULT_ACCEL
    slope_in: float = DEFAULT_SLOPE
    tie_handles: bool = False
    tie_values: bool = False
    end_case: int = END_IGNORE
    outer_handles: int = OUTER_IGNORE_IF_2
    keyframe_type: str = "bezier()"
    loop_count: int = 1
    loop_offset: int = 0
    loop_mode: int = 0
    frame_offset: int = 0


# ---------------------------------------------------------------- math helpers

def lerp(a, b, t):
    return a + t * (b - a)


def inverse_lerp(a, b, value):
    return (value - a) / (b - a)


def calc_slope(rel_slope, slope_ratio):
    new_slope = 0
    if 0 <= rel_slope <= 1:
        new_slope = lerp(0, slope_ratio, rel_slope)
    if rel_slope > 1:
        adjusted = rel_slope - 1
        exponential = (1 / (1 - adjusted)) - 1
        new_slope = lerp(slope_ratio, slope_ratio * 2, exponential)
    if -1 <= rel_slope < 0:
        new_slope = lerp(0, -slope_ratio, abs(rel_slope))
    if rel_slope < -1:
        adjusted = abs(rel_slope + 1)
        exponential = (1 / (1 - adjusted)) - 1
        new_slope = lerp(-slope_ratio, -slope_ratio * 2, exponential)
    return new_slope


def calc_rel_slope(slope, slope_ratio):
    if slope == 0:
        return 0
    if slope_ratio >= 0:
        if 0 < slope <= slope_ratio:
            return inverse_lerp(0, slope_ratio, slope)
        elif slope < 0 and slope >= -slope_ratio:
            return -inverse_lerp(0, -slope_ratio, slope)
        elif slope > slope_ratio:
            exponential = inverse_lerp(slope_ratio, 2 * slope_ratio, slope)
            return 1 + (1 - 1 / (1 + exponential))
        elif slope < -slope_ratio:
            exponential = inverse_lerp(-slope_ratio, -2 * slope_ratio, slope)
            return -(1 + (1 - 1 / (1 + exponential)))
    else:
        if slope < 0 and slope >= slope_ratio:
            return -inverse_lerp(0, -slope_ratio, slope)
        elif 0 < slope <= -slope_ratio:
            return inverse_lerp(0, slope_ratio, slope)
        elif slope > slope_ratio:
            exponential = inverse_lerp(-slope_ratio, -2 * slope_ratio, slope)
            return -(1 + (1 - 1 / (1 + exponential)))
        elif slope < -slope_ratio:
            exponential = inverse_lerp(slope_ratio, 2 * slope_ratio, slope)
            return 1 + (1 - 1 / (1 + exponential))
    return None


def _third_len(time_diff, val_diff, rel_slope, slope):
    """Handle length that corresponds to accel == 1 (shared by modify and read)."""
    angle = math.atan(slope)
    len_in_time = time_diff / math.sin(math.pi * 0.5 - angle)
    if rel_slope > 0 and val_diff != 0:
        len_in_value = val_diff / math.sin(angle)
    elif rel_slope < 0 and val_diff != 0:
        len_in_value = -val_diff / math.sin(angle)
    else:
        len_in_value = len_in_time
    return min(len_in_time, len_in_value)


def clamp_rel_slope(rel):
    return max(min(rel, MAX_REL_SLOPE), -MAX_REL_SLOPE)


def handle_vector(rel_slope, accel):
    """Bezier handle (dx, dy) in a normalised segment (time span 1, value span 1) for relative slope/accel.

    Verified against Houdini's bezier evaluation: the handle length is ``accel`` measured along the
    handle direction, where raw accel = relative accel * third_len (see modify_keyframes).
    """
    rel = clamp_rel_slope(rel_slope)
    slope = calc_slope(rel, 1.0)
    length = max(accel, 0.0) * _third_len(1.0, 1.0, rel, slope)
    angle = math.atan(slope)
    dx, dy = length * math.cos(angle), length * math.sin(angle)
    if dx > 1.0:
        # Houdini limits a handle's time extent to the segment width (verified against evaluation)
        dx, dy = 1.0, dy / dx
    return dx, dy


def handle_from_vector(dx, dy):
    """Inverse of handle_vector: (relative slope, relative accel) for a handle at (dx, dy)."""
    dx = max(dx, 1e-6)
    if dx > 1.0:
        dx, dy = 1.0, dy / dx   # beyond the segment width has no effect in Houdini
    rel = clamp_rel_slope(calc_rel_slope(dy / dx, 1.0) or 0.0)
    slope = calc_slope(rel, 1.0)
    third = _third_len(1.0, 1.0, rel, slope)
    return rel, math.hypot(dx, dy) / third


# ------------------------------------------------------------ keyframe helpers

def get_neighboring_keyframes(parm, keyframe):
    keyframes = parm.keyframes()
    frames = [kf.frame() for kf in keyframes]
    index = frames.index(keyframe.frame())
    prev_kf = keyframes[index - 1] if index > 0 else None
    next_kf = keyframes[index + 1] if index < len(keyframes) - 1 else None
    return prev_kf, next_kf


def _neighbour_data(time, value, prev_kf, next_kf, end_case):
    """Returns (prevtime, prevvalue, noprev, nexttime, nextvalue, nonext) with end case applied."""
    noprev = nonext = 0
    prevtime = prevvalue = nexttime = nextvalue = 0
    if prev_kf:
        prevtime, prevvalue = prev_kf.time(), prev_kf.value()
    else:
        noprev = 1
    if next_kf:
        nexttime, nextvalue = next_kf.time(), next_kf.value()
    else:
        nonext = 1

    if noprev == 1 or nonext == 1:
        if end_case == END_MIRROR:
            if noprev == 1 and nonext == 0:
                noprev = 0
                prevtime = time - (nexttime - time)
                prevvalue = value + (nextvalue - value)
            if noprev == 0 and nonext == 1:
                nonext = 0
                nexttime = time + (time - prevtime)
                nextvalue = value - (value - prevvalue)
        if end_case == END_CONTINUE:
            if noprev == 1 and nonext == 0:
                noprev = 0
                prevtime = time - (nexttime - time)
                prevvalue = value - (nextvalue - value)
            if noprev == 0 and nonext == 1:
                nonext = 0
                nexttime = time + (time - prevtime)
                nextvalue = value + (value - prevvalue)
    return prevtime, prevvalue, noprev, nexttime, nextvalue, nonext


def _min_max(values):
    values = list(values)
    return (min(values), max(values)) if values else (None, None)


def _all_frames(kd):
    return [kf.frame() for kfs in kd.values() for kf in kfs]


# ------------------------------------------------------------- easing: modify

def modify_keyframes(kd, s, mode, per_key=None):
    """Apply relative accel / slope. mode 0 = OUT handles, 1 = IN handles.

    ``per_key(index, mode)`` (optional) overrides the values per selected key: it returns
    ``(rel_slope, rel_accel)`` or None to leave that key alone (used by paste_easing).
    Returns the number of keyframes touched.
    """
    if not kd:
        return 0

    rel_slope_in = max(min(s.slope_in, MAX_REL_SLOPE), -MAX_REL_SLOPE)
    rel_slope_out = max(min(s.slope_out, MAX_REL_SLOPE), -MAX_REL_SLOPE)
    accel_in = max(s.accel_in, 1e-30)
    accel_out = max(s.accel_out, 1e-30)
    tie_handles = bool(s.tie_handles)
    tie_values = bool(s.tie_values)
    touched = 0

    for parm, keyframes in kd.items():
        selected_count = len(keyframes)
        ignore_outer = (
            (s.outer_handles == OUTER_IGNORE and selected_count > 1)
            or (s.outer_handles == OUTER_IGNORE_IF_2 and selected_count == 2)
        )
        selected_frames = {kf.frame() for kf in keyframes}

        for idx, keyframe in enumerate(keyframes):
            k_slope_in, k_slope_out = rel_slope_in, rel_slope_out
            k_accel_in, k_accel_out = accel_in, accel_out
            if per_key is not None:
                override = per_key(idx, mode)
                if override is None:
                    continue
                rel, acc = override
                rel = clamp_rel_slope(rel)
                acc = max(acc, 1e-30)
                if mode == 0:
                    k_slope_out, k_accel_out = rel, acc
                else:
                    k_slope_in, k_accel_in = rel, acc

            prev_kf, next_kf = get_neighboring_keyframes(parm, keyframe)

            allow_in = (not ignore_outer) or (
                prev_kf is not None and prev_kf.frame() in selected_frames)
            allow_out = (not ignore_outer) or (
                next_kf is not None and next_kf.frame() in selected_frames)

            if mode == 0 and allow_out:
                keyframe.setSlopeAuto(0)
            if mode == 1 and allow_in:
                keyframe.setInSlopeAuto(0)

            keyframe.useAccel(1)
            keyframe.useSlope(1)

            time = keyframe.time()
            value = keyframe.value()

            (prevtime, prevvalue, noprev,
             nexttime, nextvalue, nonext) = _neighbour_data(time, value, prev_kf, next_kf, s.end_case)

            if noprev == 0:
                prevvaldiff = value - prevvalue
                prevtimediff = time - prevtime
            if nonext == 0:
                nextvaldiff = nextvalue - value
                nexttimediff = nexttime - time

            if noprev == 0 and mode == 1 and allow_in:
                if tie_handles:
                    break  # (as in the HDA) IN handles follow OUT when tied
                prevsloperatio = prevvaldiff / prevtimediff
                newslopein = calc_slope(k_slope_in, prevsloperatio)
                thirdlenin = _third_len(prevtimediff, prevvaldiff, k_slope_in, newslopein)
                keyframe.setInAccel(k_accel_in * thirdlenin)
                keyframe.setInSlope(newslopein)
                touched += 1

            if nonext == 0 and mode == 0 and allow_out:
                nextsloperatio = nextvaldiff / nexttimediff
                newslopeout = calc_slope(k_slope_out, nextsloperatio)
                thirdlenout = _third_len(nexttimediff, nextvaldiff, k_slope_out, newslopeout)
                keyframe.setAccel(k_accel_out * thirdlenout)
                keyframe.setSlope(newslopeout)
                touched += 1

                if tie_handles and allow_in:
                    keyframe.setInSlopeAuto(0)
                    keyframe.setInAccel(k_accel_out * thirdlenout)
                    keyframe.setInSlope(newslopeout)

        parm.setKeyframes(keyframes)

    return touched


def apply_out_and_tied_in(kd_getter, s):
    """Apply OUT; if "Tie Values" is on (and handles aren't tied) also apply the same values to IN.

    ``kd_getter`` is a callable returning a fresh keyframes dict (keyframes are
    consumed by each apply, so the second pass re-reads them like the HDA did).
    Returns the settings that were effectively used (IN mirrored from OUT when tied).
    """
    modify_keyframes(kd_getter(), s, 0)
    if s.tie_values and not s.tie_handles:
        s = replace(s, accel_in=s.accel_out, slope_in=s.slope_out)
        modify_keyframes(kd_getter(), s, 1)
    return s


# --------------------------------------------------------------- easing: read

def read_keyframes(kd, s, mode):
    """Read relative accel/slope back from the first keyframe of each channel.

    Returns ``(rel_slope, rel_accel)`` or ``None``. Like the HDA the last channel wins.
    (The HDA version raised NameError because the neighbours were never looked up.)
    """
    if not kd:
        return None
    result = None

    for parm, keyframes in kd.items():
        for keyframe in keyframes:
            if mode == 0:
                keyframe.setSlopeAuto(0)
            if mode == 1:
                keyframe.setInSlopeAuto(0)
            keyframe.useAccel(1)
            keyframe.useSlope(1)

            time = keyframe.time()
            value = keyframe.value()
            slope = keyframe.slope()
            try:
                slope_in = keyframe.inSlope()
            except Exception:
                slope_in = 0
            accel = keyframe.accel()
            try:
                accel_in = keyframe.inAccel()
            except Exception:
                accel_in = 0
            if keyframe.isSlopeTied() == 1:
                slope_in = slope
            if keyframe.isAccelTied() == 1:
                accel_in = accel

            prev_kf, next_kf = get_neighboring_keyframes(parm, keyframe)
            (prevtime, prevvalue, noprev,
             nexttime, nextvalue, nonext) = _neighbour_data(time, value, prev_kf, next_kf, s.end_case)

            if noprev == 0 and mode == 1:
                prevvaldiff = value - prevvalue
                prevtimediff = time - prevtime
                ratio = prevvaldiff / prevtimediff
                rel_slope = calc_rel_slope(slope_in, ratio) or 0
                third = _third_len(prevtimediff, prevvaldiff, rel_slope, slope_in)
                result = (rel_slope, accel_in / third)

            if nonext == 0 and mode == 0:
                nextvaldiff = nextvalue - value
                nexttimediff = nexttime - time
                ratio = nextvaldiff / nexttimediff
                rel_slope = calc_rel_slope(slope, ratio) or 0
                third = _third_len(nexttimediff, nextvaldiff, rel_slope, slope)
                result = (rel_slope, accel / third)
            break
    return result


def read_channel(parm, keyframes, s, mode):
    """Read relative (slope, accel) of one handle side from ONE channel, honouring Outer Handles.

    OUT is always read from the first selected key. IN depends on Outer Handles:
      Include   : the first key too
      Ignore    : the last selected key
      IgnoreIf2 : 1 key -> that key; 2 or more -> the second key (only the first 2 are used)
    so with 2 keys it is "OUT of the first key, IN of the second key".
    Returns ``(rel_slope, rel_accel)`` or None (no neighbour / undefined).
    """
    keyframes = sorted(keyframes, key=lambda k: k.frame())
    if not keyframes:
        return None
    n = len(keyframes)
    key = keyframes[0]
    if mode == 1 and n > 1:
        if s.outer_handles == OUTER_IGNORE:
            key = keyframes[-1]
        elif s.outer_handles == OUTER_IGNORE_IF_2:
            key = keyframes[1]
    return _read_key_easing(parm, key, s)["out" if mode == 0 else "in"]


# ------------------------------------------------- match animation (copy / paste)

def _read_key_easing(parm, keyframe, s):
    """Relative easing of one key: {'out': (rel_slope, rel_accel) | None, 'in': ... | None}.

    None means "no such handle" (first/last key without an end case, or an undefined value).
    Same maths as read_keyframes, for both handles at once.
    """
    keyframe.setSlopeAuto(0)
    keyframe.setInSlopeAuto(0)
    keyframe.useAccel(1)
    keyframe.useSlope(1)

    time, value = keyframe.time(), keyframe.value()
    slope, accel = keyframe.slope(), keyframe.accel()
    try:
        slope_in = keyframe.inSlope()
    except Exception:
        slope_in = 0
    try:
        accel_in = keyframe.inAccel()
    except Exception:
        accel_in = 0
    if keyframe.isSlopeTied() == 1:
        slope_in = slope
    if keyframe.isAccelTied() == 1:
        accel_in = accel

    prev_kf, next_kf = get_neighboring_keyframes(parm, keyframe)
    (prevtime, prevvalue, noprev,
     nexttime, nextvalue, nonext) = _neighbour_data(time, value, prev_kf, next_kf, s.end_case)

    def rel(sl, ac, val_diff, time_diff):
        if time_diff == 0:
            return None
        ratio = val_diff / time_diff
        r = 0 if ratio == 0 else (calc_rel_slope(sl, ratio) or 0)
        third = _third_len(time_diff, val_diff, r, sl)
        return (r, ac / third) if third else None

    out = None if nonext else rel(slope, accel, nextvalue - value, nexttime - time)
    inn = None if noprev else rel(slope_in, accel_in, value - prevvalue, time - prevtime)
    return {"out": out, "in": inn}


def read_easing(kd, s):
    """Copy: the relative easing of every selected key of the first channel, in time order.

    Returns ``{"channel": path, "keys": [ {"out":..., "in":...}, ... ]}`` or None.
    """
    for parm, keyframes in kd.items():
        if keyframes:
            return {"channel": parm.path(),
                    "keys": [_read_key_easing(parm, kf, s) for kf in keyframes]}
    return None


def paste_easing(kd_getter, template, s):
    """Paste: apply copied relative easing to the selected keys of every channel.

    Key N of the template goes to selected key N of each channel. Extra target keys are left
    alone, and extra template keys are ignored. Returns the number of handles written.
    """
    keys = template["keys"]

    def per_key(idx, mode):
        if idx >= len(keys):
            return None
        return keys[idx]["out" if mode == 0 else "in"]

    s2 = replace(s, tie_handles=False, tie_values=False)
    touched = modify_keyframes(kd_getter(), s2, 0, per_key)
    touched += modify_keyframes(kd_getter(), s2, 1, per_key)
    return touched


# ------------------------------------------------------------------- utilities

def set_keyframe_type(kd, s):
    for parm, keyframes in kd.items():
        for keyframe in keyframes:
            if s.keyframe_type == "bezierauto":
                keyframe.setExpression("bezier()", hou.exprLanguage.Hscript)
                keyframe.setInSlopeAuto(1)
                keyframe.setSlopeAuto(1)
            elif s.keyframe_type == "bezier()":
                keyframe.setSlopeAuto(0)
                keyframe.setInSlopeAuto(0)
                keyframe.setExpression(s.keyframe_type, hou.exprLanguage.Hscript)
            else:
                keyframe.setExpression(s.keyframe_type, hou.exprLanguage.Hscript)
        parm.setKeyframes(keyframes)


def flip_num(num, center):
    return center - (num - center)


def duplicate_keyframe(original):
    new = hou.Keyframe()
    new.setValue(original.value())
    if not original.isValueTied():
        new.setInValue(original.inValue())
    if not original.isSlopeTied():
        new.setInSlope(original.inSlope())
    if original.isSlopeSet():
        new.setSlope(original.slope())
    if original.isSlopeAuto():
        new.setSlopeAuto(True)
    if original.isInSlopeAuto():
        new.setInSlopeAuto(True)
    if original.isAccelSet():
        new.setAccel(original.accel())
    if not original.isAccelTied():
        new.setInAccel(original.inAccel())
    new.interpretAccelAsRatio(original.isAccelInterpretedAsRatio())
    new.useAccel(original.isAccelUsed())
    new.useSlope(original.isSlopeUsed())
    new.useValue(original.isValueUsed())
    if original.isTimeSet():
        new.setTime(original.time())
    else:
        new.setFrame(original.frame())
    if original.isExpressionSet():
        new.setExpression(original.expression(), hou.exprLanguage.Hscript)
    return new


def time_reverse_keyframe(keyframe, frame_center):
    if not keyframe.isExpressionSet():
        keyframe.setExpression("bezier()", hou.exprLanguage.Hscript)
    if keyframe.expression() == "bezier()":
        new_slope = None
        new_in_slope = None
        in_slope_active = 0
        if keyframe.isSlopeTied() == 0 and keyframe.isInSlopeAuto() == 0 and keyframe.isSlopeSet() == 1:
            new_slope = -keyframe.inSlope()
            in_slope_active = 1
        if keyframe.isSlopeAuto() == 0 and keyframe.isSlopeSet() == 1:
            if in_slope_active == 0:
                new_slope = -keyframe.slope()
            else:
                new_in_slope = -keyframe.slope()
        if new_slope is not None:
            keyframe.setSlope(new_slope)
        if new_in_slope is not None:
            keyframe.setInSlope(new_in_slope)

        if keyframe.isAccelUsed() == 1:
            if keyframe.isAccelTied() == 0:
                new_accel = keyframe.inAccel()
                new_in_accel = keyframe.accel()
                keyframe.setAccel(new_accel)
                keyframe.setInAccel(new_in_accel)

    keyframe.setFrame(flip_num(keyframe.frame(), frame_center))
    return keyframe


def value_reverse_keyframe(keyframe, value_center):
    if not keyframe.isExpressionSet():
        keyframe.setExpression("bezier()", hou.exprLanguage.Hscript)
    if keyframe.expression() == "bezier()":
        new_slope = None
        new_in_slope = None
        if keyframe.isSlopeTied() == 0 and keyframe.isInSlopeAuto() == 0 and keyframe.isSlopeSet() == 1:
            new_in_slope = -keyframe.inSlope()
        if keyframe.isSlopeUsed() == 1 and keyframe.isSlopeAuto() == 0 and keyframe.isSlopeSet() == 1:
            new_slope = -keyframe.slope()
        # NB: falsy checks kept from the HDA (a slope of exactly 0 is left alone, which is a no-op anyway)
        if new_slope:
            keyframe.setSlope(new_slope)
        if new_in_slope:
            keyframe.setInSlope(new_in_slope)

    keyframe.setValue(flip_num(keyframe.value(), value_center))
    return keyframe


def copy_keyframes_to_playhead(kd, current_frame=None):
    if not kd:
        return
    if current_frame is None:
        current_frame = hou.frame()
    frame_min = min(_all_frames(kd))
    offset = current_frame - frame_min
    for parm, keyframes in kd.items():
        for keyframe in keyframes:
            keyframe.setFrame(keyframe.frame() + offset)
        parm.setKeyframes(keyframes)


def time_reverse_keyframes(kd):
    if not kd:
        return
    frames = _all_frames(kd)
    center = (min(frames) + max(frames)) / 2
    for parm, keyframes in kd.items():
        for keyframe in keyframes:
            frame = keyframe.frame()
            time_reverse_keyframe(keyframe, center)
            parm.deleteKeyframeAtFrame(frame)
        parm.setKeyframes(keyframes)


def value_reverse_keyframes(kd):
    if not kd:
        return
    for parm, keyframes in kd.items():
        vmin, vmax = _min_max(kf.value() for kf in keyframes)
        center = (vmin + vmax) / 2
        for keyframe in keyframes:
            value_reverse_keyframe(keyframe, center)
        parm.setKeyframes(keyframes)


def frame_offset_keyframes(kd, s):
    if not kd:
        return
    for parm, keyframes in kd.items():
        for keyframe in keyframes:
            frame = keyframe.frame()
            keyframe.setFrame(frame + s.frame_offset)
            parm.deleteKeyframeAtFrame(frame)
        parm.setKeyframes(keyframes)


def value_align_keyframes(kd, mode):
    """mode 0 = top (max), 1 = center, 2 = bottom (min)."""
    if not kd:
        return
    vmin, vmax = _min_max(kf.value() for kfs in kd.values() for kf in kfs)
    center = (vmax + vmin) * 0.5
    for parm, keyframes in kd.items():
        for keyframe in keyframes:
            keyframe.setValue((vmax, center, vmin)[mode])
            parm.setKeyframe(keyframe)


def time_align_keyframes(kd, mode):
    """mode 0 = left, 1 = center, 2 = right. Aligns the Nth selected key of every channel."""
    if not kd:
        return
    frame_min, frame_max = [], []
    for parm, keyframes in kd.items():
        for i, keyframe in enumerate(keyframes):
            frame = keyframe.frame()
            if len(frame_min) == i:
                frame_min.append(frame)
                frame_max.append(frame)
            else:
                frame_min[i] = min(frame_min[i], frame)
                frame_max[i] = max(frame_max[i], frame)
    frame_center = [(a + b) / 2 for a, b in zip(frame_min, frame_max)]

    for parm, keyframes in kd.items():
        for i, keyframe in enumerate(keyframes):
            new = duplicate_keyframe(keyframe)
            parm.deleteKeyframeAtFrame(keyframe.frame())
            new.setFrame((frame_min, frame_center, frame_max)[mode][i])
            parm.setKeyframe(new)


def time_distribute_keyframes(kd):
    if not kd:
        return
    frames = _all_frames(kd)
    frame_min, frame_max = min(frames), max(frames)
    width = frame_max - frame_min
    for parm, keyframes in kd.items():
        total = len(keyframes)
        if total < 2:
            continue
        for count, keyframe in enumerate(keyframes):
            new = duplicate_keyframe(keyframe)
            parm.deleteKeyframeAtFrame(keyframe.frame())
            new.setFrame(frame_min + (width / (total - 1)) * count)
            parm.setKeyframe(new)


def _take_out_handle(dst, src):
    """Give ``dst`` the OUT handle (slope / accel) of ``src`` and keep dst's own IN handle."""
    def get(fn, default=None):
        try:
            return fn()
        except Exception:
            return default

    in_auto = dst.isInSlopeAuto()
    in_slope = dst.slope() if dst.isSlopeTied() else get(dst.inSlope)
    in_accel = dst.accel() if dst.isAccelTied() else get(dst.inAccel)
    if src.isSlopeSet():
        dst.setSlope(src.slope())
    dst.setSlopeAuto(src.isSlopeAuto())
    if src.isAccelSet():
        dst.setAccel(src.accel())
    if in_auto:
        dst.setInSlopeAuto(True)
    else:
        if in_slope is not None:
            dst.setInSlope(in_slope)
        if in_accel is not None:
            dst.setInAccel(in_accel)


def loop_keyframes(kd, s):
    if not kd:
        return
    frames = _all_frames(kd)
    frame_min, frame_max = min(frames), max(frames)
    frame_center = (frame_min + frame_max) / 2

    for parm, keyframes in kd.items():
        lastkeyframe = keyframes[-1]
        lastframe = lastkeyframe.frame()
        helperframes = []
        value_last = keyframes[-1].value()
        value_first = keyframes[0].value()

        # make sure every channel has keys on the loop bounds so it loops cleanly
        if lastframe != frame_max:
            newlast = hou.Keyframe()
            newlast.setFrame(frame_max)
            newlast.setValue(lastkeyframe.value())
            newlast.setExpression("bezier()")
            lastkeyframe.setSlope(0)
            helperframes.append(newlast)

        firstkeyframe = keyframes[0]
        if firstkeyframe.frame() != frame_min:
            newfirst = hou.Keyframe()
            newfirst.setFrame(frame_min)
            newfirst.setValue(firstkeyframe.value())
            newfirst.setExpression("bezier()")
            firstkeyframe.setInSlope(0)
            helperframes.append(newfirst)

        firstkeyframe.setInSlope(0)
        lastkeyframe.setInSlopeAuto(0)
        lastkeyframe.setSlopeAuto(0)
        lastkeyframe.setSlope(0)

        keyframes = keyframes + tuple(helperframes)

        vmin, vmax = _min_max(kf.value() for kf in keyframes)
        value_center = (vmax + vmin) * 0.5

        def generate(offset):
            frame_offset = frame_max - frame_min + offset
            made = []
            for loopct in range(1, s.loop_count + 1):
                for keyframe in keyframes:
                    temp = duplicate_keyframe(keyframe)
                    temp.setFrame(keyframe.frame() + frame_offset * loopct)

                    if s.loop_mode == 1:
                        # Continue: each loop starts on the value the previous one ended on
                        temp.setValue(temp.value() + (value_last - value_first) * loopct)
                    if s.loop_mode == 2 and loopct % 2 == 1:
                        temp = time_reverse_keyframe(temp, frame_center + frame_offset * loopct)
                    if s.loop_mode == 3 and loopct % 2 == 1:
                        temp = value_reverse_keyframe(temp, value_center)
                    made.append(temp)
            return made

        def share_keys(made):
            """Offset 0: a copy landing on an existing key is merged into it (the key keeps its IN
            handle, takes the OUT handle of the copy). None if the values don't match."""
            present = list(keyframes)
            kept = []
            for k in made:
                e = next((p for p in present if abs(p.frame() - k.frame()) < 1e-4), None)
                if e is None:
                    present.append(k)
                    kept.append(k)
                elif abs(e.value() - k.value()) <= 1e-9 * max(1.0, abs(e.value())):
                    _take_out_handle(e, k)
                else:
                    return None
            return kept

        offset = max(int(s.loop_offset), 0)
        newkeyframes = share_keys(generate(0)) if offset == 0 else generate(offset)
        if newkeyframes is None:
            newkeyframes = generate(1)   # values differ (e.g. Simple): two keys can't share a frame
        keyframes = keyframes + tuple(newkeyframes)
        parm.setKeyframes(keyframes)


def describe_keyframes(kd):
    return [str(kf) for kfs in kd.values() for kf in kfs]
