"""The pixi lookup under its historical import path, which the cloud worker image imports.

Everything about the pixi executable lives in ``bionodulo.environments.pixi``.
"""
from __future__ import annotations

from bionodulo.environments.pixi import get_pixi_path

__all__ = ["get_pixi_path"]
