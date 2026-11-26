"""Subprocess entry point for the snapshot's JSON target contract."""

from contextlib import redirect_stdout
from copy import deepcopy
import importlib
import json
from pathlib import Path
import sys


def main():
    request = json.load(sys.stdin)
    sys.path.insert(0, str(Path.cwd()))
    module, function = request["target"].split(":")
    with redirect_stdout(sys.stderr):
        entrypoint = importlib.import_module(module)
        if not getattr(entrypoint, "__file__", None) or not Path(
                entrypoint.__file__).resolve().is_relative_to(Path.cwd()):
            raise ValueError("target module must be part of the snapshot")
        solve = getattr(entrypoint, function)
        outputs = [deepcopy(solve(payload)) for payload in request["inputs"]]
    json.dump(outputs, sys.stdout, allow_nan=False)


if __name__ == "__main__":
    main()
