"""Detached Nextflow runner used by the MCP server."""

import argparse
import subprocess
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("log_path")
    parser.add_argument("exit_path")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a Nextflow command is required")

    if sys.stdin.buffer.readline().strip() != b"start":
        return 1

    exit_code = 127
    with Path(args.log_path).open("a", encoding="utf-8") as log_file:
        try:
            result = subprocess.run(
                command,
                cwd=Path.cwd(),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                check=False,
            )
            exit_code = result.returncode
        except OSError as error:
            log_file.write(f"Could not start Nextflow: {error}\n")
        log_file.write(f"\nPipeline run completed <<exit-code:{exit_code}>>.\n")

    Path(args.exit_path).write_text(f"{exit_code}\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
