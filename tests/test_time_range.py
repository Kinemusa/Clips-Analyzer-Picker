import pytest

from clips_hamcuu.transcript import resolve_analysis_range
from clips_hamcuu.utils import format_timecode, parse_time_seconds


def test_parse_seconds_and_timecode():
    assert parse_time_seconds("00:30:00.500") == 1800.5
    assert parse_time_seconds(12.25) == 12.25


def test_range_limit_is_duration_not_source_position():
    assert resolve_analysis_range(3600, "00:30:00", "00:45:00") == (1800.0, 2700.0)
    with pytest.raises(ValueError, match="maximum.*1800"):
        resolve_analysis_range(3600, "00:10:00", "00:45:00")


def test_default_range_starts_at_requested_offset_and_clamps_to_source():
    assert resolve_analysis_range(3600, "00:30:00", None) == (1800.0, 2700.0)
    assert resolve_analysis_range(500, None, None) == (0.0, 500.0)


def test_explicit_end_after_source_is_rejected():
    with pytest.raises(ValueError, match="source duration"):
        resolve_analysis_range(100, 0, 101)


def test_format_timecode_rounds_milliseconds_with_carry():
    assert format_timecode(59.9996) == "00:01:00.000"


def test_decompose_options_accepts_timecode_strings():
    from clips_hamcuu.schemas import DecomposeOptions

    opts = DecomposeOptions(range_start="00:05:00", range_end="00:15:00.500")
    assert opts.range_start == 300.0
    assert opts.range_end == 900.5

