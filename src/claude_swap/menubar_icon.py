"""Compact monochrome macOS menu-bar icon: 5h half-arc gauge + ⇄ + dynamic N account dots.

Pure-Python state/tooltip helpers are import-safe without AppKit so they can be
unit-tested anywhere; AppKit is imported lazily inside the rendering functions.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from claude_swap import oauth


@dataclass(frozen=True)
class AccountSlotStatus:
    """5h availability summary for one managed account row."""

    num: str | int
    name: str
    is_active: bool
    exhausted: bool
    five_hour_pct: float | None
    seven_day_pct: float | None
    reason: str | None = None


def should_use_ring_icon(snapshot: dict, settings) -> bool:
    """Use the compact gauge icon when title shows only percentage(s)."""
    if snapshot.get("active_email") is None:
        return False
    if getattr(settings, "show_account_name", False):
        return False
    if getattr(settings, "title_scoped", False):
        return False
    if getattr(settings, "title_pct", "both") == "off":
        return False
    return True


def _live_window_pct(usage: dict | str | None, key: str, now: float) -> tuple[float | None, bool]:
    """Return ``(pct, reset_passed)`` for a usage window."""
    if not isinstance(usage, dict):
        return None, False
    window = usage.get(key)
    if oauth.window_reset_passed(window, now):
        return None, True
    if isinstance(window, dict) and isinstance(window.get("pct"), (int, float)):
        return float(window["pct"]), False
    return None, False


def active_ring_pct(
    snapshot: dict,
    settings,
    now: float | None = None,
) -> tuple[float | None, str]:
    """Return ``(pct_for_arc, label)`` for the active account's gauge."""
    now = time.time() if now is None else now
    usage = snapshot.get("active_usage")
    key = "seven_day" if getattr(settings, "title_pct", "5h") == "7d" else "five_hour"
    pct, passed = _live_window_pct(usage, key, now)
    if passed or pct is None:
        return None, "?"
    clamped = max(0.0, min(100.0, pct))
    return clamped, f"{clamped:.0f}"


def account_5h_slots(
    snapshot: dict,
    *,
    threshold: float = 90.0,
    weekly_threshold: float | None = None,
    now: float | None = None,
) -> list[AccountSlotStatus]:
    """Build per-account 5h availability states in dropdown menu order."""
    now = time.time() if now is None else now
    w_threshold = threshold if weekly_threshold is None else weekly_threshold
    slots: list[AccountSlotStatus] = []

    for row in snapshot.get("accounts") or []:
        (
            num, email, is_active, display, last_good, alias, disabled,
            _fetched_at, _login_expires_at, quarantined,
        ) = row
        name = alias if alias else email.split("@", 1)[0]
        usage = display if isinstance(display, dict) else (last_good if isinstance(last_good, dict) else None)
        pct5, passed5 = _live_window_pct(usage, "five_hour", now)
        pct7, _passed7 = _live_window_pct(usage, "seven_day", now)
        # A passed 5h reset means the 5h bucket has refreshed back to available.
        effective_pct5 = 0.0 if passed5 else pct5

        exhausted = False
        reason: str | None = None
        if disabled:
            exhausted, reason = True, "disabled"
        elif quarantined or isinstance(display, str):
            exhausted, reason = True, "unavailable"
        elif isinstance(usage, dict) and isinstance(usage.get("rejected"), dict) and not oauth.window_reset_passed(usage["rejected"], now):
            exhausted, reason = True, "rejected"
        elif effective_pct5 is not None and effective_pct5 >= threshold:
            exhausted, reason = True, "5h-full"
        elif pct7 is not None and pct7 >= w_threshold:
            exhausted, reason = True, "7d-full"

        slots.append(
            AccountSlotStatus(
                num=num,
                name=name,
                is_active=bool(is_active),
                exhausted=exhausted,
                five_hour_pct=pct5,
                seven_day_pct=pct7,
                reason=reason,
            )
        )
    return slots


def format_status_tooltip(
    slots: list[AccountSlotStatus],
    *,
    language: str = "en",
    attention: bool = False,
) -> str:
    """Multi-line hover tooltip showing remaining 5h accounts and per-slot status."""
    if not slots:
        return "claude-swap"

    zh = language == "zh-Hans"
    total = len(slots)
    available = sum(1 for s in slots if not s.exhausted)
    active = next((s for s in slots if s.is_active), None)

    if active is not None:
        pct_text = f"{active.five_hour_pct:.0f}%" if active.five_hour_pct is not None else "?"
        header = (
            f"5h 可用 {available}/{total} · 当前 {active.name} ({pct_text})"
            if zh else
            f"5h available {available}/{total} · active {active.name} ({pct_text})"
        )
    else:
        header = (
            f"5h 可用 {available}/{total}"
            if zh else
            f"5h available {available}/{total}"
        )

    lines = [header]
    if attention:
        lines.append("⚠ 自动切换已停止，点击菜单重启" if zh else "⚠ Auto-switch stopped, click menu to restart")

    reason_labels = {
        "disabled": "已停用" if zh else "disabled",
        "unavailable": "不可用" if zh else "unavailable",
        "rejected": "已受限" if zh else "rejected",
        "5h-full": "5h 已满" if zh else "5h full",
        "7d-full": "周已满" if zh else "weekly full",
    }

    for s in slots:
        if s.is_active:
            mark = "▭" if s.exhausted else "▬"
        else:
            mark = "○" if s.exhausted else "●"
        p5 = f"{s.five_hour_pct:.0f}%" if s.five_hour_pct is not None else "?"
        p7 = f"{s.seven_day_pct:.0f}%" if s.seven_day_pct is not None else "?"
        detail = f"5h {p5} · 周 {p7}" if zh else f"5h {p5} · 7d {p7}"
        if s.reason and s.reason in reason_labels:
            detail += f" ({reason_labels[s.reason]})"
        lines.append(f"{mark} #{s.num} {s.name}  {detail}")

    return "\n".join(lines)


def _icon_layout() -> dict:
    """Fixed 19x22pt geometry (35pt total in macOS menu bar, matching Watchman)."""
    content_w = 19.0
    return {
        "height": 22.0,
        "content_w": content_w,
        # macOS adds ~8pt outer gutter on each side of an NSStatusItem -> 35pt total.
        "item_length": content_w,
    }


def render_status_icon(
    pct: float | None,
    label: str,
    slots: list[AccountSlotStatus],
    *,
    attention: bool = False,
    auto_switch_enabled: bool = True,
):
    """Render 10B: crisp 2x Retina template NSImage (5h half-arc + ⇄ + dynamic N bottom slots)."""
    import AppKit as A

    del label  # Intentionally numberless; exact percentage lives in hover tooltip.
    layout = _icon_layout()
    w = layout["content_w"]
    h = layout["height"]
    scale = 2.0

    rep = A.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None,
        int(round(w * scale)),
        int(round(h * scale)),
        8,
        4,
        True,
        False,
        A.NSCalibratedRGBColorSpace,
        0,
        0,
    )
    rep.setSize_((w, h))

    ctx = A.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    A.NSGraphicsContext.saveGraphicsState()
    try:
        A.NSGraphicsContext.setCurrentContext_(ctx)

        def ink(alpha: float = 1.0):
            return A.NSColor.colorWithWhite_alpha_(0.0, alpha)

        cx = w / 2.0
        # Standard AppKit coordinates (y=0 bottom, y=22 top):
        # Top 180-deg semicircle sweeps clockwise from 180 deg (left) to 0 deg (right).
        arc_cy = 9.4
        r = 7.9
        lw = 1.95

        track = A.NSBezierPath.bezierPath()
        track.setLineWidth_(lw)
        track.setLineCapStyle_(A.NSLineCapStyleRound)
        track.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
            (cx, arc_cy), r, 180.0, 0.0, True
        )
        ink(0.22).setStroke()
        track.stroke()

        if pct is not None and pct > 0:
            frac = max(0.0, min(1.0, pct / 100.0))
            fg = A.NSBezierPath.bezierPath()
            fg.setLineWidth_(lw)
            fg.setLineCapStyle_(A.NSLineCapStyleRound)
            fg.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                (cx, arc_cy), r, 180.0, 180.0 - 180.0 * frac, True
            )
            ink(1.0).setStroke()
            fg.stroke()

        # Center dome: subtle '!' if auto-switch stopped unexpectedly; otherwise crisp ⇄
        # (slightly lighter when auto-switch is turned off).
        if attention:
            font_ex = A.NSFont.boldSystemFontOfSize_(8.8)
            attrs_ex = {A.NSFontAttributeName: font_ex, A.NSForegroundColorAttributeName: ink(0.95)}
            ex = A.NSString.stringWithString_("!")
            ex_sz = ex.sizeWithAttributes_(attrs_ex)
            ex.drawAtPoint_withAttributes_((cx - ex_sz.width / 2.0, arc_cy - 1.2), attrs_ex)
        else:
            cy_glyph = 11.3
            hw, dy, hd = 2.8, 1.35, 1.25
            ink(0.66 if auto_switch_enabled else 0.28).setStroke()
            p = A.NSBezierPath.bezierPath()
            p.setLineWidth_(1.0)
            p.setLineCapStyle_(A.NSLineCapStyleRound)
            p.setLineJoinStyle_(A.NSLineJoinStyleRound)
            # Top arrow -> right
            p.moveToPoint_((cx - hw, cy_glyph + dy))
            p.lineToPoint_((cx + hw, cy_glyph + dy))
            p.moveToPoint_((cx + hw - hd, cy_glyph + dy + hd))
            p.lineToPoint_((cx + hw, cy_glyph + dy))
            p.lineToPoint_((cx + hw - hd, cy_glyph + dy - hd))
            # Bottom arrow -> left
            p.moveToPoint_((cx + hw, cy_glyph - dy))
            p.lineToPoint_((cx - hw, cy_glyph - dy))
            p.moveToPoint_((cx - hw + hd, cy_glyph - dy + hd))
            p.lineToPoint_((cx - hw, cy_glyph - dy))
            p.lineToPoint_((cx - hw + hd, cy_glyph - dy - hd))
            p.stroke()

        # Bottom dynamic N account slots (1..5 dots/pill, 6+ equal-width micro-pills)
        n = len(slots)
        by = 4.3
        if 1 <= n <= 5:
            d = 2.35 if n <= 4 else 2.0
            step = min(4.6, 15.2 / max(1, n - 1)) if n > 1 else 0.0
            span = step * (n - 1)
            for i, slot in enumerate(slots):
                dx = cx - span / 2.0 + i * step
                if slot.is_active:
                    pw, ph = d + 1.0, d
                    rect = ((dx - pw / 2.0, by - ph / 2.0), (pw, ph))
                    path = A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, ph / 2.0, ph / 2.0)
                    if slot.exhausted:
                        path.setLineWidth_(0.85)
                        ink(0.55).setStroke()
                        path.stroke()
                    else:
                        ink(1.0).setFill()
                        path.fill()
                else:
                    rect = ((dx - d / 2.0, by - d / 2.0), (d, d))
                    path = A.NSBezierPath.bezierPathWithOvalInRect_(rect)
                    if slot.exhausted:
                        path.setLineWidth_(0.85)
                        ink(0.44).setStroke()
                        path.stroke()
                    else:
                        ink(0.72).setFill()
                        path.fill()
        elif n >= 6:
            total_w = 17.6
            gap = 1.1
            seg_w = max(1.0, (total_w - gap * (n - 1)) / n)
            x0 = cx - total_w / 2.0
            for i, slot in enumerate(slots):
                sx = x0 + i * (seg_w + gap)
                sh = 2.6 if slot.is_active else 2.0
                rect = ((sx, by - sh / 2.0), (seg_w, sh))
                path = A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, 0.9, 0.9)
                ink(0.18 if slot.exhausted else (1.0 if slot.is_active else 0.70)).setFill()
                path.fill()
    finally:
        A.NSGraphicsContext.restoreGraphicsState()

    img = A.NSImage.alloc().initWithSize_((w, h))
    img.addRepresentation_(rep)
    img.setTemplate_(True)
    return img, float(layout["item_length"])


def apply_status_bar(
    app,
    snapshot: dict,
    settings,
    policy,
    fallback_title: str,
    *,
    attention: bool = False,
) -> bool:
    """Update the rumps app's NSStatusItem with the compact gauge icon or text fallback."""
    import AppKit as A

    now = time.time()
    slots = account_5h_slots(
        snapshot,
        threshold=getattr(policy, "threshold", 90.0),
        weekly_threshold=getattr(policy, "weekly_threshold", None),
        now=now,
    )
    tooltip = format_status_tooltip(
        slots,
        language=getattr(settings, "language", "en"),
        attention=attention,
    )
    nsapp = getattr(app, "_nsapp", None)
    nsitem = getattr(nsapp, "nsstatusitem", None) if nsapp is not None else None
    button = nsitem.button() if nsitem is not None and hasattr(nsitem, "button") else None

    if should_use_ring_icon(snapshot, settings):
        pct, label = active_ring_pct(snapshot, settings, now=now)
        img, item_length = render_status_icon(
            pct,
            label,
            slots,
            attention=attention,
            auto_switch_enabled=bool(getattr(settings, "auto_switch_enabled", True)),
        )
        app._icon_nsimage = img
        app._title = ""
        app._desired_status_length = item_length
        app._desired_status_tooltip = tooltip
        if nsitem is not None:
            nsitem.setImage_(img)
            nsitem.setTitle_("")
            nsitem.setLength_(item_length)
            if button is not None:
                button.setToolTip_(tooltip)
        return True

    # Classic text fallback (account name enabled, scoped models in title, or off/empty)
    app._icon_nsimage = None
    app._desired_status_length = float(A.NSVariableStatusItemLength)
    app._desired_status_tooltip = tooltip
    if nsitem is not None:
        nsitem.setImage_(None)
        nsitem.setLength_(A.NSVariableStatusItemLength)
        if button is not None:
            button.setToolTip_(tooltip)
    app.title = fallback_title
    return False
