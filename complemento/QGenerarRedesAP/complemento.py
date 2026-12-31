import csv, os, traceback
from qgis.PyQt.QtCore import QCoreApplication, QSettings, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QComboBox, QCompleter, QDialog, QDoubleSpinBox, QFormLayout, QLabel, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout)
from qgis.core import Qgis, QgsApplication, QgsCoordinateTransform, QgsMessageLog, QgsProject, QgsTask
from qgis.gui import QgsFileWidget
from . import dependencias
try: from qgis.PyQt.QtGui import QAction
except ImportError: from qgis.PyQt.QtWidgets import QAction

AQUI = os.path.dirname(__file__)
CLAVE = 'QGenerarRedesAP/carpeta'

class Tarea(QgsTask):
    def __init__(self, dlg, args):
        super().__init__('Generar red de agua potable'); self.dlg, self.args = dlg, args; self.res = self.error = None
    def run(self):
        try:
            from . import motor
            self.res = motor.generar(*self.args); return True
        except Exception as e:
            self.error = str(e) or type(e).__name__; QgsMessageLog.logMessage(traceback.format_exc(), 'QGenerarRedesAP', Qgis.MessageLevel.Critical); return False
    def finished(self, ok): self.dlg.terminar(self, ok)

class Dialogo(QDialog):
    def __init__(self, iface):
        super().__init__(iface.mainWindow()); self.iface = iface; self.tarea = None
        self.setWindowTitle('Generar red de agua potable'); self.resize(560, 520); v = QVBoxLayout(self); f = QFormLayout(); v.addLayout(f)
        self.pob = QComboBox(); self.pob.setEditable(True); self.pob.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        with open(os.path.join(AQUI, 'poblaciones_candidatas.csv'), encoding='utf-8') as h:
            for x in sorted(csv.DictReader(h), key=lambda x: (x['nombre'], x['codigo'])):
                self.pob.addItem(f"{x['nombre']} | {x['departamento']} | {x['personas']} personas | {x['codigo']}", x['codigo'])
        c = self.pob.completer(); c.setFilterMode(Qt.MatchFlag.MatchContains); c.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.pob.setCurrentIndex(-1); self.pob.lineEdit().setPlaceholderText('Escriba el nombre de la población'); f.addRow('Población', self.pob)
        self.met = QComboBox(); self.met.addItem('IA (modelo entrenado)', True); self.met.addItem('Reglas', False); f.addRow('Trazado', self.met)
        self.den = QDoubleSpinBox(); self.den.setRange(.3, .9); self.den.setSingleStep(.1); self.den.setValue(.5)
        self.den.setToolTip('0,3: red ramificada. 0,9: tubería en casi todas las calles.'); f.addRow('Densidad de la red', self.den)
        self.car = QgsFileWidget(); self.car.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.car.setFilePath(QSettings().value(CLAVE, os.path.join(os.path.expanduser('~'), 'RedesAP'))); f.addRow('Guardar en', self.car)
        self.inst = QPushButton('Instalar paquetes de Python que faltan'); self.inst.clicked.connect(self.instalar); v.addWidget(self.inst)
        self.bot = QPushButton('Generar red'); self.bot.setDefault(True); self.bot.clicked.connect(self.generar); v.addWidget(self.bot)
        self.txt = QTextBrowser(); v.addWidget(self.txt); v.addWidget(QLabel('Red sintética: es verosímil, no es la red real de la población.'))
        cre = QLabel('Desarrollado por: Ing. MSc. Jorge Ayala Niño de Guzmán'); cre.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cre.setStyleSheet('font-weight: bold; color: #0070a8;'); v.addWidget(cre); self.revisar()

    def revisar(self):
        m = dependencias.faltan(); self.inst.setVisible(bool(m)); self.bot.setEnabled(not m)
        self.txt.setPlainText(f"Faltan paquetes de Python: {', '.join(m)}.\n\nSe instalarán desde pypi.org en una carpeta propia, sin cambiar los que trae QGIS:\n{dependencias.CARPETA}" if m else '')

    def instalar(self):
        self.txt.setPlainText('Instalando. Puede tardar unos minutos.'); self.inst.setEnabled(False); QCoreApplication.processEvents()
        try: dependencias.instalar(dependencias.faltan()); self.revisar()
        except Exception as e: self.txt.setPlainText(f'No se pudo instalar:\n{e}')
        finally: self.inst.setEnabled(True)

    def generar(self):
        i = self.pob.findText(self.pob.currentText()); cod = self.pob.itemData(i) if i >= 0 else None
        if not cod: self.txt.setPlainText('Elija una población de la lista.'); return
        car = self.car.filePath(); QSettings().setValue(CLAVE, car)
        self.tarea = Tarea(self, (cod, self.met.currentData(), self.den.value(), car)); self.archivo = os.path.join(car, cod + '.gpkg')
        if os.path.exists(self.archivo) and not self.confirmar(): return
        self.bot.setEnabled(False); self.txt.setPlainText('Generando la red. La primera vez descarga los datos del censo.'); QgsApplication.taskManager().addTask(self.tarea)

    def confirmar(self):
        B = QMessageBox.StandardButton
        return QMessageBox.question(self, 'Reemplazar red', f'Ya existe {self.archivo}.\nSi la corrigió a mano, perderá esos cambios. ¿Reemplazarla?', B.Yes | B.No, B.No) == B.Yes

    def terminar(self, t, ok):
        self.bot.setEnabled(True)
        if not ok: self.txt.setPlainText(f'No se pudo generar la red:\n{t.error or "se canceló"}\n\nEl detalle está en el panel Mensajes de registro, pestaña QGenerarRedesAP.'); return
        try:
            from . import capas
            S, C = t.res; capas.guardar(C, self.archivo); L = capas.agregar(self.archivo, f"{S['nombre'].title()} ({S['codigo']})"); cv = self.iface.mapCanvas()
            if cv: cv.setExtent(QgsCoordinateTransform(L[0].crs(), cv.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(L[0].extent())); cv.refresh()
        except Exception as e:
            QgsMessageLog.logMessage(traceback.format_exc(), 'QGenerarRedesAP', Qgis.MessageLevel.Critical); self.txt.setPlainText(f'La red se calculó, pero no se pudo cargar:\n{e}'); return
        F = [('Personas servidas', S['personas_servidas']), ('Caudal máximo horario', f"{S['caudal_max_horario_l_s']} l/s"), ('Tubería', f"{S['tuberia_km']} km"), ('Mallas', S['mallas']),
             ('Presión en hora pico', f"{S['presion_min_m']} a {S['presion_max_m']} m.c.a."), ('Presión estática máxima', f"{S['estatica_max_m']} m.c.a."), ('Altura del tanque sobre el terreno', f"{S['torre_tanque_m']} m")]
        h = '<table cellpadding="3">' + ''.join(f'<tr><td>{a}</td><td><b>{b}</b></td></tr>' for a, b in F) + '</table>'
        if S['requiere_zonas_presion']: h += '<p><b>Necesita zonas de presión:</b> supera 70 m.c.a. de presión estática.</p>'
        self.txt.setHtml(h + f'<p>Guardado en {self.archivo} y en el archivo .inp de EPANET.</p>')

class QGenerarRedesAP:
    def __init__(self, iface): self.iface = iface; self.dlg = None
    def initGui(self):
        self.acc = QAction(QIcon(os.path.join(AQUI, 'icono.svg')), 'Generar red de agua potable', self.iface.mainWindow()); self.acc.triggered.connect(self.abrir)
        self.iface.addPluginToMenu('QGenerarRedesAP', self.acc); self.iface.addToolBarIcon(self.acc)
    def unload(self):
        self.iface.removePluginMenu('QGenerarRedesAP', self.acc); self.iface.removeToolBarIcon(self.acc)
        if self.dlg: self.dlg.close(); self.dlg = None
    def abrir(self):
        if not self.dlg: self.dlg = Dialogo(self.iface)
        self.dlg.show(); self.dlg.raise_()
