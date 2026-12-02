"""Desktop entry point and a scriptable interface to the same tools."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import __version__
from .files import Context, ToolError


def main(argv: list[str] | None = None) -> int:
    from .tools import CATALOG, TOOLS

    parser = argparse.ArgumentParser(prog="smartpdf", description="SmartPDF Toolkit")
    parser.add_argument("--version", action="version", version=__version__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list", action="store_true", help="show all available tools")
    modes.add_argument("--tool", choices=CATALOG, help="run one tool instead of opening the desktop app")
    modes.add_argument("--describe", choices=CATALOG, help="show a tool's options")
    modes.add_argument("--gui-smoke", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--input", "-i", action="append", type=Path, default=[], help="input file, repeatable")
    parser.add_argument("--output", "-o", type=Path, help="output file")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="set a tool option")
    parser.add_argument("--secret", action="append", default=[], metavar="KEY", help="prompt for a secret option")
    args = parser.parse_args(argv)
    if args.list:
        for tool in TOOLS:
            print(f"{tool.key:20} {tool.title}")
        return 0
    if args.describe:
        tool = CATALOG[args.describe]
        print(tool.description)
        print(f"Inputs: {tool.minimum}–{tool.maximum}. Output extension: {tool.suffix}")
        for option in tool.options:
            choices = f" ({', '.join(option.choices)})" if option.choices else ""
            print(f"{option.name:18} {option.label}{choices}. Default: {option.default or '(empty)'}")
        return 0
    if not args.tool:
        from .app import launch

        launch(smoke_report=args.gui_smoke)
        return 0
    if args.output is None:
        parser.error("--output is required with --tool")
    tool = CATALOG[args.tool]
    sensitive = {option.name for option in tool.options if option.kind == "secret"}
    options = {}
    for expression in args.set:
        key, equal, value = expression.partition("=")
        if not equal or not key or key in sensitive:
            parser.error("Use KEY=VALUE for regular options and --secret KEY for passwords.")
        options[key] = value
    for key in args.secret:
        if key not in sensitive:
            parser.error("--secret expects the key of a password option.")
        options[key] = getpass.getpass(f"{key}: ")
    try:
        outcome = tool.run(args.input, args.output, options, Context())
    except (ToolError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps({"output": str(args.output), "result": outcome}, ensure_ascii=False))
    return 0
