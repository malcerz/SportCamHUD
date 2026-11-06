"""Optional evidence collector for --test-intel-export; uses the real GUI."""
import json
import threading
import time
import os
from pathlib import Path

from PySide6.QtCore import QTimer


def install(window, directory, *, toggle=False):
    from src.gui.qt.signals import get_signals
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    tab = window._render_tab
    state = dict(start=None, last=None, ended=False, samples=[], gaps=[], actions=[])
    stats_lock = threading.Lock()
    reservations = set()
    channel_stats = dict(acquired=0, delivered=0, released=0, busy_skips=0,
                         max_outstanding=0, installed=False)

    def instrument(channel):
        # Harness only: measure reservations through GUI acknowledgement.
        acquire, release, deliver = channel.try_acquire, channel.release, channel.deliver

        def measured_acquire():
            ticket = acquire()
            with stats_lock:
                reservations.intersection_update(t for t in list(reservations) if channel.valid(t))
                if ticket is not None:
                    reservations.add(ticket)
                    channel_stats['acquired'] += 1
                    channel_stats['max_outstanding'] = max(channel_stats['max_outstanding'], len(reservations))
                elif channel.is_enabled():
                    channel_stats['busy_skips'] += 1
            return ticket

        def measured_release(ticket):
            release(ticket)
            with stats_lock:
                reservations.discard(ticket)
                channel_stats['released'] += 1

        def measured_deliver(ticket, raw, width, height):
            with stats_lock:
                channel_stats['delivered'] += int(channel.valid(ticket))
            deliver(ticket, raw, width, height)

        channel.try_acquire, channel.release, channel.deliver = measured_acquire, measured_release, measured_deliver
        channel_stats['installed'] = True

    def save():
        rows = dict(state)
        with stats_lock:
            rows['channel_stats'] = dict(channel_stats)
        rows['preview_threads'] = [t.name for t in threading.enumerate()
                                   if t.name == 'intel_preview_tap']
        rows['pixmap_cleared'] = tab.hud_preview_label.pixmap() is None or tab.hud_preview_label.pixmap().isNull()
        rows['channel_released'] = tab._intel_preview_channel is None
        (out / 'gui.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')

    def frame(payload):
        if not (isinstance(payload, tuple) and len(payload) == 6 and payload[1] == 'intel_tap'):
            return
        now = time.perf_counter()
        pix = tab.hud_preview_label.pixmap()
        index = len(state['samples'])
        valid = bool(pix is not None and not pix.isNull())
        row = dict(qpc_s=now, visible=tab.hud_preview_label.isVisible(),
                   pixmap=valid, text=tab.hud_preview_label.text(),
                   thread=threading.current_thread().name,
                   width=pix.width() if valid else 0, height=pix.height() if valid else 0)
        if valid and index < int(os.environ.get('TELEM_PREVIEW_EVIDENCE_MAX_FILES', '2')):
            pix.save(str(out / f'gui_{index:02d}.png'))
        state['samples'].append(row)
        save()
        if index == 0 and os.environ.get('TELEM_PREVIEW_DISPLAY_CHECKS') == '1':
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            geometry = window.geometry()
            checks = []
            def capture(stage):
                view = tab.hud_preview_label
                full = view._fullscreen_view
                target = full or view
                image = target.pixmap()
                checks.append(dict(stage=stage, label=[target.width(), target.height()],
                                   pixmap=[image.width(), image.height()],
                                   source=[view._source.width(), view._source.height()],
                                   fullscreen=view._fullscreen is not None))
                target.grab().save(str(out / ('display_'+stage+'.png')))
                (out/'display.json').write_text(json.dumps(checks, indent=2))
            capture('normal')
            window.resize(max(1100, window.width()-320), max(700, window.height()-160))
            def resized():
                capture('resized')
                QTest.mouseDClick(tab.hud_preview_label, Qt.LeftButton)
                QTimer.singleShot(150, expanded)
            def expanded():
                capture('fullscreen')
                QTest.keyClick(tab.hud_preview_label._fullscreen, Qt.Key_Escape)
                QTimer.singleShot(100, restored)
            def restored():
                capture('restored')
                window.setGeometry(geometry)
            QTimer.singleShot(150, resized)

    def tick():
        now = time.perf_counter()
        if tab._rendering:
            channel = getattr(tab, '_intel_preview_channel', None)
            if channel is not None and not channel_stats['installed']:
                instrument(channel)
            if state['start'] is None:
                state['start'] = now
            if state['last'] is not None:
                state['gaps'].append((now - state['last']) * 1000)
            state['last'] = now
            # Change the actual checkbox only after at least one GPU sample.
            if toggle and state['samples']:
                age = now - state['samples'][0]['qpc_s']
                if age >= 2.4 and not state['actions']:
                    tab.chk_hud_preview.setChecked(False)
                    state['actions'].append(dict(action='off', qpc_s=now))
                elif age >= 3.2 and len(state['actions']) == 1:
                    tab.chk_hud_preview.setChecked(True)
                    state['actions'].append(dict(action='on', qpc_s=now))
        elif state['start'] is not None and not state['ended']:
            state['ended'] = True
            QTimer.singleShot(100, save)

    get_signals().sig_export_preview_ready.connect(frame)
    timer = QTimer(window)
    timer.timeout.connect(tick)
    timer.start(20)
    window._intel_preview_evidence_timer = timer
