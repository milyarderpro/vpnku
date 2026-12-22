import json
import sys
from typing import Any

from vpn_manager.arguments import parse_arguments, parser
from vpn_manager.errors import VpnError
from vpn_manager.services.doctor import diagnose


def emit(payload: dict[str, Any], json_output: bool, exit_code: int) -> int:
    if json_output:
        print(json.dumps({"schema_version": 1, **payload}, ensure_ascii=False))
    elif "message" in payload:
        print(payload["message"], file=sys.stderr if exit_code else sys.stdout)
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return exit_code


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    json_output = "--json" in arguments
    try:
        options = parse_arguments(arguments)
        if options.command == "doctor":
            report = diagnose()
            return emit(report, json_output, int(bool(report["missing_packages"])))
        if json_output:
            return emit({"commands": ["doctor"]}, True, 0)
        parser().print_help()
        return 0
    except VpnError as error:
        return emit({"message": str(error)}, json_output, error.exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
