import pytest

from claude_swap.menubar import MenuBarSettings
from claude_swap.menubar_icon import (
    account_5h_slots,
    active_ring_pct,
    format_status_tooltip,
    should_use_ring_icon,
)


def _row(
    num,
    email,
    *,
    active=False,
    display=None,
    last_good=None,
    alias=None,
    disabled=False,
    fetched_at=1000.0,
    login_expires_at=None,
    quarantined=False,
):
    return (
        num,
        email,
        active,
        display,
        last_good if last_good is not None else (display if isinstance(display, dict) else None),
        alias,
        disabled,
        fetched_at,
        login_expires_at,
        quarantined,
    )


def test_should_use_ring_icon_respects_display_settings():
    snap = {"active_email": "a@example.com", "active_usage": {"five_hour": {"pct": 36.0}}}
    assert should_use_ring_icon(snap, MenuBarSettings(show_account_name=False, title_pct="5h"))
    assert should_use_ring_icon(snap, MenuBarSettings(show_account_name=False, title_pct="both"))
    assert should_use_ring_icon(snap, MenuBarSettings(show_account_name=False, title_pct="7d"))
    assert not should_use_ring_icon(snap, MenuBarSettings(show_account_name=True, title_pct="5h"))
    assert not should_use_ring_icon(snap, MenuBarSettings(show_account_name=False, title_pct="off"))
    assert not should_use_ring_icon(snap, MenuBarSettings(show_account_name=False, title_scoped=True))
    assert not should_use_ring_icon({"active_email": None}, MenuBarSettings(show_account_name=False))


def test_active_ring_pct_handles_windows_and_passed_resets():
    future = "2099-01-01T00:00:00+00:00"
    past = "2020-01-01T00:00:00+00:00"
    snap = {
        "active_email": "a@example.com",
        "active_usage": {
            "five_hour": {"pct": 58.6, "resets_at": future},
            "seven_day": {"pct": 12.0, "resets_at": future},
        },
    }
    assert active_ring_pct(snap, MenuBarSettings(title_pct="5h"), now=1_700_000_000) == (58.6, "59")
    assert active_ring_pct(snap, MenuBarSettings(title_pct="7d"), now=1_700_000_000) == (12.0, "12")

    expired_snap = {
        "active_email": "a@example.com",
        "active_usage": {"five_hour": {"pct": 95.0, "resets_at": past}},
    }
    assert active_ring_pct(expired_snap, MenuBarSettings(title_pct="5h"), now=1_700_000_000) == (None, "?")


def test_account_5h_slots_tracks_exhausted_and_available_accounts():
    future = "2099-01-01T00:00:00+00:00"
    past = "2020-01-01T00:00:00+00:00"
    snap = {
        "accounts": [
            _row(1, "a@x.com", alias="acc1", display={"five_hour": {"pct": 95.0, "resets_at": future}, "seven_day": {"pct": 20.0}}),
            _row(2, "b@x.com", alias="acc2", active=True, display={"five_hour": {"pct": 42.0, "resets_at": future}, "seven_day": {"pct": 10.0}}),
            # 5h reset already passed -> available again even though stored pct was 100
            _row(3, "c@x.com", alias="acc3", display={"five_hour": {"pct": 100.0, "resets_at": past}, "seven_day": {"pct": 30.0}}),
            _row(4, "d@x.com", alias="acc4", disabled=True, display={"five_hour": {"pct": 0.0}}),
        ]
    }
    slots = account_5h_slots(snap, threshold=90.0, weekly_threshold=97.0, now=1_700_000_000)
    assert [(s.num, s.is_active, s.exhausted, s.reason) for s in slots] == [
        (1, False, True, "5h-full"),
        (2, True, False, None),
        (3, False, False, None),
        (4, False, True, "disabled"),
    ]

    tip_zh = format_status_tooltip(slots, language="zh-Hans")
    assert "5h 可用 2/4" in tip_zh
    assert "▬ #2 acc2" in tip_zh
    assert "○ #1 acc1" in tip_zh
    assert "● #3 acc3" in tip_zh


def test_render_status_icon_template_and_compact_width():
    pytest.importorskip("AppKit")
    from claude_swap.menubar_icon import AccountSlotStatus, render_status_icon

    slots4 = [
        AccountSlotStatus(1, "a1", False, True, 96.0, 20.0, "5h-full"),
        AccountSlotStatus(2, "a2", True, False, 59.0, 8.0),
        AccountSlotStatus(3, "a3", False, False, 0.0, 50.0),
        AccountSlotStatus(4, "a4", False, False, 0.0, 10.0),
    ]
    img, length = render_status_icon(59.0, "59", slots4)
    assert img.isTemplate() is True
    assert length == 19.0
    assert img.TIFFRepresentation()

    # Single account and 6+ accounts keep the exact same 19pt footprint
    img1, length1 = render_status_icon(100.0, "100", [slots4[1]], auto_switch_enabled=False)
    assert img1.isTemplate() is True
    assert length1 == 19.0

    slots6 = slots4 + [
        AccountSlotStatus(5, "a5", False, False, 0.0, 10.0),
        AccountSlotStatus(6, "a6", False, True, 99.0, 10.0, "5h-full"),
    ]
    img6, length6 = render_status_icon(None, "?", slots6, attention=True)
    assert img6.isTemplate() is True
    assert length6 == 19.0
