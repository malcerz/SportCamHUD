from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QApplication, QComboBox
from src.ffmpeg import backend_capabilities as bc
from src.gui.qt.tabs.render_tab import RenderTab

@pytest.mark.parametrize('vendor,cpu', [('intel',True),('amd',True),('nv',True),('unknown',True),('none',False)])
def test_generic_universal(monkeypatch, vendor, cpu):
    app = QApplication.instance() or QApplication([])
    caps = SimpleNamespace(amd_available=vendor=='amd', nvidia_available=vendor=='nv', intel_available=vendor=='intel', cpu_available=cpu)
    monkeypatch.setattr(bc, 'query_backend_capabilities', lambda: caps)
    backends = bc.get_available_backends(caps)
    assert backends.count('generic') == 1
    assert bc.validate_backend_available('generic', caps) == (True, '')
    assert bc.resolve_supported_backend('generic', caps) == 'generic'
    tab = SimpleNamespace(cmb_encoder=QComboBox())
    RenderTab._populate_encoders(tab, requested_encoder='generic')
    assert tab.cmb_encoder.currentData() == 'generic'
    assert tab.cmb_encoder.model().item(tab.cmb_encoder.findData('generic')).isEnabled()
    RenderTab._populate_encoders(tab)
    assert tab.cmb_encoder.currentData() == 'generic'
    assert sum(tab.cmb_encoder.itemData(i)=='generic' for i in range(tab.cmb_encoder.count())) == 1
    assert app
