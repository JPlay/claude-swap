"""Compact monochrome macOS menu-bar icon: 5h ring gauge + account status dots.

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
    """Use the compact ring+dots icon when title shows only percentage(s)."""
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
    """Return ``(pct_for_arc, center_label)`` for the active account's ring."""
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


def _icon_layout(slot_count: int, attention: bool = False) -> dict:
    """Geometry (in pt) for the 22pt-tall status item template image."""
    ring_size = 19.0
    attn_w = 5.0 if attention else 0.0
    if slot_count <= 1:
        dots_w = 0.0
        gap = 0.0
        cols = 0
        per_col = 0
        dot_d = 3.0
        pill_w = 5.2
        v_step = 0.0
        col_step = 0.0
    else:
        gap = 2.0
        cols = 1 if slot_count <= 5 else 2
        per_col = (slot_count + cols - 1) // cols
        dot_d = 2.8 if per_col <= 4 else 2.3
        pill_w = 4.2 if per_col <= 4 else 3.8
        if per_col <= 1:
            v_step = 0.0
        elif per_col <= 3:
            v_step = 5.4
        elif per_col == 4:
            v_step = 5.0
        else:
            v_step = 15.6 / (per_col - 1)
        col_step = pill_w + 1.8
        dots_w = (cols - 1) * col_step + pill_w + 0.4

    content_w = attn_w + ring_size + gap + dots_w
    return {
        "height": 22.0,
        "attn_w": attn_w,
        "ring_size": ring_size,
        "gap": gap,
        "cols": cols,
        "per_col": per_col,
        "dot_d": dot_d,
        "pill_w": pill_w,
        "v_step": v_step,
        "col_step": col_step,
        "content_w": content_w,
        # macOS already adds ~8pt outer gutter on each side of an NSStatusItem,
        # so matching the content width avoids double-padding.
        "item_length": float(int(content_w + 0.999)),
    }


def render_status_icon(
    pct: float | None,
    label: str,
    slots: list[AccountSlotStatus],
    *,
    attention: bool = False,
):
    """Render a crisp 2x Retina monochrome template NSImage + target status item length."""
    import AppKit as A

    layout = _icon_layout(len(slots), attention=attention)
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

        cy = h / 2.0
        x = 0.0

        # Subtle '!' indicator only when the auto-switch engine stopped unexpectedly.
        if attention:
            font_ex = A.NSFont.boldSystemFontOfSize_(11.0)
            attrs_ex = {A.NSFontAttributeName: font_ex, A.NSForegroundColorAttributeName: ink(1.0)}
            ex = A.NSString.stringWithString_("!")
            ex_sz = ex.sizeWithAttributes_(attrs_ex)
            ex.drawAtPoint_withAttributes_((0.5, cy - ex_sz.height / 2.0), attrs_ex)
            x += layout["attn_w"]

        # 19pt monochrome ring gauge (slightly thinner stroke gives bigger, crisper center digits)
        ring_size = layout["ring_size"]
        cx = x + ring_size / 2.0
        r = 8.6
        lw = 1.65

        track = A.NSBezierPath.bezierPathWithOvalInRect_(((cx - r, cy - r), (r * 2, r * 2)))
        track.setLineWidth_(lw)
        ink(0.24).setStroke()
        track.stroke()

        if pct is not None and pct > 0:
            frac = max(0.0, min(1.0, pct / 100.0))
            arc = A.NSBezierPath.bezierPath()
            arc.setLineWidth_(lw)
            arc.setLineCapStyle_(A.NSLineCapStyleRound)
            # Standard AppKit coords (y up): 90 deg is 12 o'clock, clockwise decreases angle.
            arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                (cx, cy), r, 90.0, 90.0 - 360.0 * frac, True
            )
            ink(1.0).setStroke()
            arc.stroke()

        fsize = 7.4 if len(label) >= 3 else 9.8
        font = A.NSFont.monospacedDigitSystemFontOfSize_weight_(fsize, A.NSFontWeightBold)
        attrs = {A.NSFontAttributeName: font, A.NSForegroundColorAttributeName: ink(1.0)}
        ns = A.NSString.stringWithString_(label)
        sz = ns.sizeWithAttributes_(attrs)
        ns.drawAtPoint_withAttributes_((cx - sz.width / 2.0, cy - sz.height / 2.0 + 0.15), attrs)

        # Vertical per-account 5h status dots (top-to-bottom = dropdown order)
        if layout["cols"] > 0:
            start_x = x + ring_size + layout["gap"]
            per_col = layout["per_col"]
            dot_d = layout["dot_d"]
            pill_w = layout["pill_w"]
            v_step = layout["v_step"]
            col_step = layout["col_step"]

            for idx, slot in enumerate(slots):
                col = idx // per_col
                row = idx % per_col
                n_in_col = min(per_col, len(slots) - col * per_col)
                span = v_step * (n_in_col - 1)
                dy = cy + span / 2.0 - row * v_step
                dx = start_x + col * col_step

                if slot.is_active:
                    rect = ((dx, dy - dot_d / 2.0), (pill_w, dot_d))
                    path = A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                        rect, dot_d / 2.0, dot_d / 2.0
                    )
                    if slot.exhausted:
                        ink(0.54).setStroke()
                        path.setLineWidth_(0.95)
                        path.stroke()
                    else:
                        ink(1.0).setFill()
                        path.fill()
                else:
                    rect = ((dx, dy - dot_d / 2.0), (dot_d, dot_d))
                    path = A.NSBezierPath.bezierPathWithOvalInRect_(rect)
                    if slot.exhausted:
                        ink(0.48).setStroke()
                        path.setLineWidth_(0.95)
                        path.stroke()
                    else:
                        ink(0.88).setFill()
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
    """Update the rumps app's NSStatusItem with the ring+dots icon or text fallback.

    Returns True when the ring icon is active and applied (or queued for launch).
    """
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
        img, item_length = render_status_icon(pct, label, slots, attention=attention)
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
