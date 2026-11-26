"""First-visible-frame mode of the application's canonical GUI harness.

Uses the production window, decoder, load signals and preparations. Never seeks,
plays or refreshes to obtain the first frame. JSONL distinguishes composition,
GUI delivery and actual widget visibility; screen grabs include native video.
"""
import argparse
import json
import threading
import time
from pathlib import Path

from PySide6.QtCore import QTimer, QPoint


def install(app, window, ctrl):
    parser = argparse.ArgumentParser()
    parser.add_argument('--video', required=True, help='Comma-separated sequential loads')
    parser.add_argument('--fit', default='')
    parser.add_argument('--gpx', default='')
    parser.add_argument('--gps-audit', action='store_true')
    parser.add_argument('--cold-telemetry', action='store_true')
    parser.add_argument('--tile-limit', type=int, default=400)
    parser.add_argument('--layout', default='')
    parser.add_argument('--evidence', required=True)
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--rescue-tabs', action='store_true')
    parser.add_argument('--load-tab', choices=['project', 'rendering'], default='project')
    parser.add_argument('--switch-during-load', action='store_true')
    parser.add_argument('--visit-settings-first', action='store_true')
    parser.add_argument('--hold-seconds', type=int, default=0)
    parser.add_argument('--reopen-saved', action='store_true')
    parser.add_argument('--supersede-with', default='', help='Replace the load while its HUD worker is running')
    args, _ = parser.parse_known_args()
    if args.layout:
        from src.gui.layout_manager import normalize_layout
        ctrl.layout = normalize_layout(Path(args.layout).resolve(), 1280, 720)
        ctrl._startup_preset_path = str(Path(args.layout).resolve())
        ctrl._working_layout_active = True
    output = Path(args.evidence)
    output.mkdir(parents=True, exist_ok=True)
    videos = args.video.split(',')
    events = []
    rows = []
    state = {'index': -1, 'start': time.perf_counter(), 'visible': None, 'rescue': False, 'finishing': False}
    lock = threading.Lock()

    def record(stage, **extra):
        row = dict(timestamp=time.time(), elapsed_s=time.perf_counter()-state['start'],
                   generation=getattr(ctrl, '_project_load_generation', 0),
                   material=videos[state['index']] if 0 <= state['index'] < len(videos) else '',
                   video=str(getattr(ctrl, 'video_path', '')), stage=stage,
                   thread=threading.current_thread().name, **extra)
        with lock:
            events.append(row)
            with (output/'events.jsonl').open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(row, default=str)+'\n')

    def wrap(obj, name, stage):
        original = getattr(obj, name)
        def call(*a, **kw):
            record(stage+'_start')
            result = original(*a, **kw)
            record(stage+'_done')
            return result
        setattr(obj, name, call)

    from src.gui.qt._mixins import project_mixin
    read_cache = project_mixin.read_processed_cache
    write_cache = project_mixin.write_processed_cache
    state['telemetry_cache_hit'] = None
    def traced_cache(path, *a, **kw):
        if args.cold_telemetry and state['index'] == 0:
            state['telemetry_cache_hit'] = False
            record('telemetry_cache', source=str(path), hit=False, simulated_cold=True)
            return None
        result = read_cache(path, *a, **kw)
        hit = project_mixin._processed_cache_has_payload(result)
        state['telemetry_cache_hit'] = hit
        record('telemetry_cache', source=str(path), hit=hit)
        return result
    project_mixin.read_processed_cache = traced_cache
    if args.cold_telemetry:
        project_mixin.write_processed_cache = lambda path, telemetry, *a, **kw: None

    if args.gps_audit and args.tile_limit > 0:
        from src.integrations.esri import esri_client
        orig_fetch = esri_client.fetch_tiles
        state['fetched_in_load'] = 0
        def guarded_fetch(keys, *a, **kw):
            rem = max(0, args.tile_limit - state.get('fetched_in_load', 0))
            if len(keys) > rem:
                record('tile_limit_triggered', requested=len(keys), allowed=rem, limit=args.tile_limit)
                keys = list(keys)[:rem]
            n = orig_fetch(keys, *a, **kw) if keys else 0
            state['fetched_in_load'] = state.get('fetched_in_load', 0) + n
            return n
        esri_client.fetch_tiles = guarded_fetch

    for name, stage in [('_probe_candidate_video_state', 'metadata'),
                        ('_start_hud_data_preparation', 'hud_prepare'),
                        ('_render_preview_sync', 'compose')]:
        if hasattr(ctrl, name):
            wrap(ctrl, name, stage)
    def on_gui_frame(img):
        vis = window.preview.isVisible()
        hid = window.preview.isHidden()
        px = window.preview.hud_overlay.hud_pixmap is not None
        if vis and not hid and state.get('first_gui_frame_s') is None:
            state['first_gui_frame_s'] = time.perf_counter() - state['start']
        record('gui_frame', size=[img.width(), img.height()], visible=vis, hidden=hid, pixmap=px)
    ctrl.signals.sig_preview_frame_ready.connect(on_gui_frame)
    def on_hud_progress(snapshot):
        state['hud_snapshot'] = snapshot
        record('hud_progress', snapshot=snapshot)
    ctrl.signals.sig_hud_preparation.connect(on_hud_progress)

    def hud_frame_state(prep):
        # The application closes its preparation tracker (prep -> None) in the same call that
        # finishes 'hud_frame' when that is the last active stage, so a finished load is
        # identified from the last published snapshot (P10.43; previously never reachable).
        if prep is not None:
            return prep.state_of('hud_frame')
        snap = state.get('hud_snapshot') or {}
        if (getattr(ctrl, 'project_ready', False) and snap.get('state') == 'HUD_READY'
                and snap.get('generation') == getattr(ctrl, '_project_load_generation', None)):
            return next((st.get('state') for st in snap.get('stages', []) if st.get('key') == 'hud_frame'), None)
        return None
    ctrl.signals.sig_hud_model_ready.connect(lambda: record('hud_model_ready',
        provider_ready=getattr(ctrl, '_prepared_hud_provider', None) is not None))
    ctrl.signals.sig_hud_data_prepared.connect(lambda result: record('hud_worker_delivered',
        error=result.get('error'), provider_ready=getattr(ctrl, '_prepared_hud_provider', None) is not None))
    ctrl.signals.sig_export_readiness_changed.connect(lambda: record('readiness_event',
        state=getattr(ctrl, '_last_project_preparation_state', None)))
    ctrl.signals.sig_project_load_state.connect(lambda s: record('load_state', snapshot=s))
    ctrl.signals.sig_progress.connect(lambda pct, msg: record('progress', percent=pct, message=msg))
    ctrl.signals.sig_error.connect(lambda msg: record('error', message=msg))
    window.tabs.currentChanged.connect(lambda index: record('tab', index=index,
        visible=window.preview.isVisible(), hidden=window.preview.isHidden()))
    player = getattr(ctrl, 'mpv_player', None)
    if player is not None:
        @player.property_observer('seekable')
        def decoder_ready(name, value):
            if value:
                record('decoder_ready')

    def grab(label):
        screen = window.screen()
        pos = window.preview.stacked_widget.mapToGlobal(QPoint(0, 0))
        rect = window.preview.stacked_widget.rect()
        screen.grabWindow(0).save(str(output/f'{state["index"]}_{label}_screen.png'))
        if window.preview.isVisible():
            screen.grabWindow(0, pos.x(), pos.y(), rect.width(), rect.height()).save(
                str(output/f'{state["index"]}_{label}_preview.png'))

    def save_layers():
        # Layer evidence that does not depend on desktop capture: MPV's own decoded video frame
        # (screenshot-raw, rotation applied by the player) and the HUD overlay pixmap.
        idx = state['index']
        player = getattr(ctrl, 'mpv_player', None)
        try:
            if player is not None:
                player.screenshot_raw('video').save(str(output/f'{idx}_mpv_video.png'))
        except Exception as exc:
            record('mpv_screenshot_error', error=repr(exc))
        try:
            pm = window.preview.hud_overlay.hud_pixmap
            if pm is not None and not pm.isNull():
                pm.save(str(output/f'{idx}_hud_overlay.png'))
        except Exception as exc:
            record('hud_pixmap_error', error=repr(exc))
        try:
            window.grab().save(str(output/f'{idx}_window_grab.png'))
        except Exception as exc:
            record('window_grab_error', error=repr(exc))

    def shutdown(code):
        # Normal application shutdown (closeEvent + controller cleanup) before leaving the event loop:
        # app.exit() alone left SportCamHUD_prepared_gen_* (prepared HUD generations) in TEMP (P10.43).
        timer.stop()
        try:
            window.close()
            if hasattr(ctrl, 'cleanup_temporary_resources'):
                ctrl.cleanup_temporary_resources()
        except Exception as exc:
            record('shutdown_error', error=repr(exc))
        app.exit(code)

    def next_load():
        state['index'] += 1
        if state['index'] >= len(videos):
            (output/'results.json').write_text(json.dumps(rows, indent=2, default=str), encoding='utf-8')
            record('harness_done')
            code = 0 if all(row['pass'] for row in rows) else 2
            QTimer.singleShot(args.hold_seconds * 1000, lambda: shutdown(code))
            return
        if args.gps_audit and state['index'] > 0:
            from src.project_preparation import ProjectMapPreparation
            ProjectMapPreparation.instance().signature = None
        state.update(start=time.perf_counter(), visible=None, first_gui_frame_s=None, rescue=False, finishing=False,
                     superseded=False, fetched_in_load=0, telemetry_cache_hit=None)
        if args.load_tab == 'rendering':
            window.tabs.setCurrentWidget(window._render_tab)
        elif ctrl.project_ready:
            window.tabs.setCurrentWidget(window._project_tab)
        record('load_begin', requested_video=videos[state['index']])
        ctrl.signals.sig_files_selected.emit([videos[state['index']]], args.gpx, args.fit)
        if args.switch_during_load:
            QTimer.singleShot(300, lambda: window.tabs.setCurrentWidget(window._render_tab))

    def finish(passed, elapsed):
        state['finishing'] = True  # native screen grabs can process Qt events
        if args.gps_audit and passed:
            from tools.map_gps_audit import audit
            audit(ctrl, output/f'gps_{state["index"]}')
        prep = ctrl._hud_prep_current()
        from src.project_preparation import ProjectMapPreparation
        from src.integrations.esri import esri_client
        map_snap = ProjectMapPreparation.instance().snapshot()
        req_tiles = int(map_snap.get('required', 0))
        dl_tiles = int(map_snap.get('downloaded', 0))
        rss_mb = ram_gb = 0.0
        try:
            import psutil
            rss_mb = round(psutil.Process().memory_info().rss / (1024**2), 2)
            ram_gb = round(psutil.virtual_memory().used / (1024**3), 2)
        except Exception:
            pass
        rows.append(dict(video=videos[state['index']],
            mode='COLD' if state['index'] == 0 else 'WARM',
            **{'pass': passed and not state['rescue']}, first_gui_frame_s=state.get('first_gui_frame_s'),
            first_visible_s=state['visible'], elapsed_s=elapsed,
            ready_s=elapsed, map_prep_s=map_snap.get('elapsed_s', 0.0),
            planned_tiles=req_tiles, downloaded_tiles=dl_tiles,
            tile_cache_hits=max(0, req_tiles - dl_tiles), tile_cache_misses=dl_tiles,
            telemetry_cache_hit=state.get('telemetry_cache_hit'),
            esri_session_bytes=esri_client.session_bytes(),
            rss_mb=rss_mb, system_ram_gb=ram_gb,
            map_prep=map_snap,
            rescued=state['rescue'], preview_visible=window.preview.isVisible(),
            preview_hidden=window.preview.isHidden(), prepared=ctrl._prepared_hud_provider is not None,
            hud_frame=hud_frame_state(prep)))
        grab('visible' if passed else 'timeout')
        save_layers()
        provider = ctrl._prepared_hud_provider
        if args.reopen_saved and state['index'] == 0:
            saved = ctrl._save_project_layout()
            rows[-1]['saved_layout'] = str(saved)
            if saved:
                ctrl._startup_preset_path = str(saved)
                ctrl._working_layout_active = False
        window.tabs.setCurrentWidget(window._settings_tab)
        rows[-1]['settings_hud_hidden'] = not window.preview.hud_overlay.isVisible()
        window.tabs.setCurrentWidget(window._project_tab)
        rows[-1]['provider_reused_on_tabs'] = provider is ctrl._prepared_hud_provider
        QTimer.singleShot(100, next_load)

    def poll():
        if state['finishing'] or state['index'] >= len(videos) or state['index'] < 0:
            return
        elapsed = time.perf_counter()-state['start']
        if args.supersede_with and not state['superseded'] and (getattr(ctrl, '_hud_data_state', {}) or {}).get('building'):
            record('supersede_load', replacement=args.supersede_with)
            state['superseded'] = True
            videos[state['index']] = args.supersede_with
            state['start'] = time.perf_counter()
            ctrl.signals.sig_files_selected.emit([args.supersede_with], args.gpx, args.fit)
            return
        preview = window.preview
        prep = ctrl._hud_prep_current()
        pixmap = preview.hud_overlay.hud_pixmap if preview.is_using_mpv() else preview.image_label.pixmap()
        visible = (Path(getattr(ctrl, 'video_path', None) or '') == Path(videos[state['index']])
                   and preview.isVisible() and pixmap is not None and not pixmap.isNull()
                   and (not preview.is_using_mpv() or preview.hud_overlay.isVisible())
                   and ctrl._last_preview_hud_data is not None
                   and hud_frame_state(prep) == 'done')
        if visible:
            if state['visible'] is None:
                state['visible'] = elapsed
                record('first_visible', mpv=preview.is_using_mpv())
            if args.gps_audit:
                from src.project_preparation import ProjectMapPreparation
                mp_state = ProjectMapPreparation.instance().snapshot().get('state')
                if mp_state not in ('ready', 'error') or not getattr(ctrl, 'project_ready', False):
                    if elapsed > args.timeout:
                        finish(False, elapsed)
                    return
                ctrl._render_preview_sync()
            finish(True, elapsed)
            return
        if elapsed > args.timeout:
            finish(False, elapsed)
            return
        if args.rescue_tabs and elapsed > 25 and ctrl._prepared_hud_provider is not None and not state['rescue']:
            grab('before_rescue')
            record('rescue', hidden=preview.isHidden(), pixmap=pixmap is not None)
            state['rescue'] = True
            window.tabs.setCurrentWidget(window._render_tab)
            window.tabs.setCurrentWidget(window._project_tab)

    timer = QTimer(window)
    timer.timeout.connect(poll)
    timer.start(50)
    window._first_preview_harness_timer = timer
    if args.visit_settings_first:
        window.tabs.setCurrentWidget(window._settings_tab)
        window.tabs.setCurrentWidget(window._load_tab)
    QTimer.singleShot(200, next_load)
