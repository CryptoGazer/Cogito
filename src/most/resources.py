"""Files the code ships with (docs/bugs.md #57): the default config, the neutral posts, the built hub, the case sets.

From a checkout they are read where they live in the repository; an installed wheel carries copies in most/_data
(pyproject.toml, [tool.hatch.build.targets.wheel.force-include]). The checkout wins, so editing config.toml or
rebuilding the hub takes effect at once while developing.
"""
from __future__ import annotations

from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_CHECKOUT = _PACKAGE.parents[1]  # src/most -> the repository root


def resolve(checkout: Path, package: Path, in_checkout: str, in_package: str) -> Path:
    here = checkout / in_checkout
    return here if here.exists() else package / "_data" / in_package


def resource(in_checkout: str, in_package: str) -> Path:
    """`in_checkout`, relative to the repository root, if it exists; else `in_package`, relative to most/_data."""
    return resolve(_CHECKOUT, _PACKAGE, in_checkout, in_package)
