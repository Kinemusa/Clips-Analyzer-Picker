import pytest

from clips_hamcuu.cli import build_parser


def test_parser_rejects_render_command():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["render", "clips.json"])


def test_new_cli_name():
    assert build_parser().prog == "clips-analyzer-picker"
