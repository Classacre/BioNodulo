from __future__ import annotations




def test_host_diagnostics_reports_python_sandbox_prerequisites(monkeypatch) -> None:
    from bionodulo.manager import diagnostics
    from bionodulo.manager import runtime_installer

    monkeypatch.setattr(diagnostics, "_HOST_DIAGNOSTICS_CACHE", None)
    monkeypatch.setattr(runtime_installer, "get_pixi_path", lambda: "/usr/bin/pixi")
    monkeypatch.setattr(
        diagnostics.shutil,
        "which",
        lambda executable: {
            "python3": "/usr/bin/python3",
            "python": "/usr/bin/python",
            "node": "/usr/bin/node",
            "Rscript": None,
            "bwrap": "/usr/bin/bwrap",
            "newuidmap": "/usr/bin/newuidmap",
            "newgidmap": None,
        }.get(executable),
    )

    payload = diagnostics.host_diagnostics()

    assert payload["checks"]["bwrap"]["available"] is True
    assert payload["checks"]["newuidmap"]["available"] is True
    assert payload["checks"]["newgidmap"]["available"] is False
    assert payload["checks"]["newgidmap"]["required"] is True
    assert "newgidmap" in payload["missing_required"]
