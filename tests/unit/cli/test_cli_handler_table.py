"""Every CLI subcommand has a handler; unknown/empty commands print help."""

import argparse

from knowledge_portal import cli


def _subcommands() -> set[str]:
    parser = cli.build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def test_every_subcommand_has_a_handler_and_vice_versa():
    assert _subcommands() == set(cli._HANDLERS)


def test_no_command_prints_help(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["knowledge-portal"])
    cli.main()
    assert "usage:" in capsys.readouterr().out
