"""Generate Python bindings for the protobuf sources in contracts/proto."""

import re
from pathlib import Path

from grpc_tools import protoc

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "contracts" / "proto"
OUTPUT = ROOT / "app" / "clients" / "proto"

if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    arguments = [
        "protoc", f"-I{SOURCE}", f"--python_out={OUTPUT}", f"--grpc_python_out={OUTPUT}",
        *(str(path) for path in sorted(SOURCE.glob("*.proto"))),
    ]
    if status := protoc.main(arguments):
        raise SystemExit(status)
    for path in OUTPUT.glob("*_pb2*.py"):
        code = path.read_text(encoding="utf-8")
        code = re.sub(r"^import (\w+_pb2) as ", r"from . import \1 as ", code, flags=re.MULTILINE)
        path.write_text(code, encoding="utf-8")
