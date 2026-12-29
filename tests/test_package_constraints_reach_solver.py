"""The concrete pin that one broken release cost a run.

Whether every version a node names reaches its environment is checked, node by
node and package by package, in ``tests/environments/test_node_versions.py``.
This file keeps the case that started it: NanoPlot declared
``python-kaleido: 0.2.1``, the solver knew no pin for it and installed kaleido
1.3, which no longer has ``kaleido.scopes.plotly`` -- so the run died at import
before reading a single read.
"""

from __future__ import annotations

from bionodulo.environments.constants import PACKAGE_MIN_VERSIONS


def test_nanoplot_pins_kaleido_below_the_breaking_release() -> None:
    """The concrete regression: kaleido 1.x removed `kaleido.scopes.plotly`."""
    from bionodulo.nodes.builtin.long_read_family.nanoplot import NanoPlotQCNode

    assert "python-kaleido" in NanoPlotQCNode.REQUIRED_CONDA_PACKAGES
    assert PACKAGE_MIN_VERSIONS["python-kaleido"].startswith("0.")
