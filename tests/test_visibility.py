"""Unit tests for NDock visibility rules & parabolic magnification math."""
from ndock.visibility import compute_should_hide, parabolic_scale, rects_overlap


def test_rects_overlap():
    assert rects_overlap((0, 0, 100, 100), (50, 50, 100, 100))
    assert not rects_overlap((0, 0, 100, 100), (100, 0, 50, 50))
    assert not rects_overlap((0, 0, 100, 100), (0, 200, 100, 50))


def test_visibility_modes():
    dock = (600, 1000, 720, 80)
    overlapping = (500, 200, 900, 840)
    clear = (50, 50, 600, 400)

    assert compute_should_hide("always", False, dock, overlapping, True) is False
    assert compute_should_hide("autohide", False, dock, clear) is True
    assert compute_should_hide("autohide", True, dock, overlapping) is False

    assert compute_should_hide("smart", False, dock, None) is False
    assert compute_should_hide("smart", False, dock, clear) is False
    assert compute_should_hide("smart", False, dock, overlapping) is True
    assert compute_should_hide("smart", False, dock, overlapping, active_is_minimized=True) is False
    assert compute_should_hide("smart", True, dock, overlapping) is False


def test_parabolic_scale():
    assert parabolic_scale(0, 140, 1.5) == 1.5
    assert parabolic_scale(140, 140, 1.5) == 1.0
    assert parabolic_scale(200, 140, 1.5) == 1.0
    mid = parabolic_scale(70, 140, 1.5)
    assert 1.24 <= mid <= 1.26
