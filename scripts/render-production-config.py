from __future__ import annotations

import argparse
import ipaddress
import os
import sys
import tempfile
from pathlib import Path
from typing import Final


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--edge-subnet", required=True)
    return parser.parse_args()


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        path.chmod(0o644)
    finally:
        if temporary.exists():
            temporary.unlink()


args: Final = parse_args()
edge_network: Final = ipaddress.ip_network(args.edge_subnet, strict=True)
source: Final = args.source.read_text(encoding="utf-8")

managed_keys: Final = (
    "use_x_forwarded_for",
    "mcp_trusted_proxy_ranges",
    "mcp_xff_num_trusted_hops",
    "trusted_proxy_ranges",
)
existing_keys: Final = tuple(key for key in managed_keys if f"  {key}:" in source)
if existing_keys:
    raise RuntimeError(
        "Source config already defines managed forwarded-header settings: " + ", ".join(existing_keys)
    )

security_settings: Final = f"""  use_x_forwarded_for: true
  mcp_trusted_proxy_ranges:
    - {edge_network.with_prefixlen}
  mcp_xff_num_trusted_hops: 1
  trusted_proxy_ranges:
    - {edge_network.with_prefixlen}
"""
section_marker: Final = "general_settings:\n"
if section_marker in source:
    if source.count(section_marker) != 1:
        raise RuntimeError("Expected one general_settings section")
    rendered: Final = source.replace(section_marker, section_marker + security_settings, 1)
else:
    rendered = source.rstrip() + "\n\ngeneral_settings:\n" + security_settings

atomic_write(args.target, rendered)
sys.stdout.write(
    f"rendered_config={args.target}\n"
    f"source_config={args.source}\n"
    f"trusted_proxy_subnet={edge_network.with_prefixlen}\n"
    "trusted_proxy_hops=1\n"
)
