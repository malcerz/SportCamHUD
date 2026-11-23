"""Test helper: a real prepared HUD model whose TEMP data is released after the test.

``prepare_intel_hud_data()`` publishes the model in the process-wide ``_HUD_DATA_STORE``
and writes its columns/native states to ``%TEMP%/SportCamHUD_prepared_*``.  Production
owners (GUI, queue) release it through ``clear_hud_data_store()``; a test that calls the
builder directly has to do the same, otherwise every run leaves directories behind.

Release order mirrors production ownership:
1. export views derived during the test (each holds a ``view_*`` lease on the base model),
2. the test's own entry in ``_HUD_DATA_STORE`` (by identity, never a global clear),
3. the base model itself, without ``force``: a still active consumer defers the cleanup
   instead of having its mmaps closed underneath it, and the helper reports that as a leak.

A model the store already held before the call (built by someone else) is never released.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path


def _owned_dir(provider):
    temp_dir = getattr(provider, "_temp_dir", None)
    return Path(temp_dir) if temp_dir else None


@contextmanager
def prepared_hud_model(ctx, monkeypatch=None):
    """Yield ``(data, views)`` for ``prepare_intel_hud_data(ctx)``; release everything on exit.

    With ``monkeypatch`` every export view built from the model through
    ``src.prepared_hud_frames.prepare_export_view`` is recorded in ``views`` and released
    before the base model.
    """
    from src.ffmpeg import intel_native_exporter as ine
    import src.prepared_hud_frames as phf

    with ine._HUD_DATA_LOCK:
        foreign = {id(e["data"].get("provider")) for e in ine._HUD_DATA_STORE.values()
                   if isinstance(e.get("data"), dict)}
    views = []
    data = ine.prepare_intel_hud_data(ctx)
    base = data["provider"]
    owned = id(base) not in foreign

    if monkeypatch is not None:
        real_view = phf.prepare_export_view

        def recording_view(provider, cut_regions):
            view = real_view(provider, cut_regions)
            if view is not provider:
                views.append(view)
            return view

        monkeypatch.setattr(phf, "prepare_export_view", recording_view)

    try:
        yield data, views
    finally:
        if monkeypatch is not None:
            monkeypatch.setattr(phf, "prepare_export_view", real_view)
        leaks = []
        export = data.get("export_provider")
        derived = list(views)
        if owned and export is not None and export is not base:
            derived.append(export)
        for view in reversed(derived):
            view_dir = _owned_dir(view)
            if not view.cleanup():
                leaks.append(f"view {view_dir}: cleanup deferred, consumers={sorted(view._consumers)}")
        if owned:
            with ine._HUD_DATA_LOCK:
                for fp, entry in list(ine._HUD_DATA_STORE.items()):
                    if isinstance(entry.get("data"), dict) and entry["data"].get("provider") is base:
                        del ine._HUD_DATA_STORE[fp]
            base_dir = _owned_dir(base)
            if not base.cleanup():
                leaks.append(f"model {base_dir}: cleanup deferred, consumers={sorted(base._consumers)}")
            elif base_dir is not None and base_dir.exists():
                leaks.append(f"model {base_dir}: directory still present")
        if leaks:
            raise AssertionError("prepared HUD TEMP not released: " + "; ".join(leaks))
