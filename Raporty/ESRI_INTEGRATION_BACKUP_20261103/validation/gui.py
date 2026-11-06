import os,pathlib,io,sqlite3,tempfile
from unittest.mock import patch
from PIL import Image
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox,QLabel
import src.export_paths as ep
from src.moving_map import get_shared_tile_cache
from src.integrations.esri import esri_client
from src.gui.qt.tabs.settings_tab import SettingsTab
root=pathlib.Path(os.environ['ESRI_RUN_DIR']); base=pathlib.Path(tempfile.mkdtemp(dir=root,prefix='gui_')); a=base/'a'; b=base/'b'; a.mkdir();b.mkdir();ep.save_map_tile_cache_dir(a)
c=get_shared_tile_cache(); out=io.BytesIO();Image.new('RGB',(256,256),'red').save(out,'JPEG'); blob=out.getvalue();c.put(2,1,1,'satellite',blob); esri_client._store((2,1,1),blob)
app=QApplication.instance() or QApplication([]);tab=SettingsTab();tab._is_map_busy=lambda:False;tab.show();app.processEvents();tab.btn_refresh_map_cache.click(); texts=' '.join(x.text() for x in tab.map_cache_group.findChildren(QLabel));assert 'trwałego cache SQLite' in texts and 'Wyczyść cache usuwa także kafelki Esri' in texts
print('INITIAL',tab.lbl_map_cache_stats.text(),'ESRI_RAM',len(esri_client._tiles));assert '1 kafelków' in tab.lbl_map_cache_stats.text()
with patch.object(QFileDialog,'getExistingDirectory',return_value=str(b)),patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(QMessageBox,'information'):
 tab.btn_browse_map_cache.click()
print('MOVE',pathlib.Path(tab.edit_map_cache_dir.text())==b.resolve(),'STATS',tab.lbl_map_cache_stats.text(),'ESRI_RAM',len(esri_client._tiles));assert '1 kafelków' in tab.lbl_map_cache_stats.text() and not esri_client._tiles
esri_client._store((2,1,1),blob)
with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(QMessageBox,'information'):
 tab.btn_clear_map_cache.click()
print('CLEAR',tab.lbl_map_cache_stats.text(),'ESRI_RAM',len(esri_client._tiles));assert '0 kafelków' in tab.lbl_map_cache_stats.text() and not esri_client._tiles
with sqlite3.connect(str(b/'tilecache.sqlite')) as db: assert db.execute('select count(*) from tiles').fetchone()[0]==0
with sqlite3.connect(str(a/'tilecache.sqlite')) as db: assert db.execute('select count(*) from tiles').fetchone()[0]==1
tab.close()
