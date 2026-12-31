import csv, os, traceback
from qgis.PyQt.QtCore import QCoreApplication, QSettings, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QCompleter, QDialog, QDoubleSpinBox, QFormLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QTextBrowser, QVBoxLayout)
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
        self.setWindowTitle('Generar red de agua potable'); self.resize(560, 720); v = QVBoxLayout(self); f = QFormLayout(); v.addLayout(f)
        self.pob = QComboBox(); self.pob.setEditable(True); self.pob.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.censo = {}
        with open(os.path.join(AQUI, 'poblaciones_candidatas.csv'), encoding='utf-8') as h:
            for x in sorted(csv.DictReader(h), key=lambda x: (x['nombre'], x['codigo'])):
                self.pob.addItem(f"{x['nombre']} | {x['departamento']} | {x['personas']} personas | {x['codigo']}", x['codigo']); self.censo[x['codigo']] = float(x['crecimiento_pct'])
        c = self.pob.completer(); c.setFilterMode(Qt.MatchFlag.MatchContains); c.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.pob.setCurrentIndex(-1); self.pob.lineEdit().setPlaceholderText('Escriba el nombre de la población'); f.addRow('Población', self.pob)
        self.met = QComboBox(); self.met.addItem('IA (modelo entrenado)', True); self.met.addItem('Reglas', False); f.addRow('Trazado', self.met)
        self.den = QDoubleSpinBox(); self.den.setRange(.3, .9); self.den.setSingleStep(.1); self.den.setValue(.5)
        self.den.setToolTip('0,3: red ramificada. 0,9: tubería en casi todas las calles.'); f.addRow('Densidad de la red', self.den)
        gru = QGroupBox('Solo para la red proyectada'); fp = QFormLayout(gru)
        self.per = QSpinBox(); self.per.setRange(1, 40); self.per.setValue(20); self.per.setSuffix(' años'); fp.addRow('Período de diseño', self.per)
        self.cre = QDoubleSpinBox(); self.cre.setRange(0, 15); self.cre.setSingleStep(.1); self.cre.setValue(2.7); self.cre.setSuffix(' % anual')
        self.cre.setToolTip('Se llena con el crecimiento del municipio entre los censos 2012 y 2024, entre 1 y 5 %. Puede cambiarlo.'); fp.addRow('Crecimiento', self.cre)
        self.amo = QCheckBox('Bajar la tasa hasta 3 % al final del período, si es mayor'); self.amo.setChecked(True); fp.addRow('', self.amo)
        self.dot = QSpinBox(); self.dot.setRange(0, 400); self.dot.setSpecialValueText('Automática, NB 689'); self.dot.setSuffix(' l/hab-d')
        self.dot.setToolTip('Dotación actual. En 0 se toma de la Tabla 2.2 de la NB 689.'); f.addRow('Dotación', self.dot); v.addWidget(gru)
        self.pob.currentIndexChanged.connect(self.poner_crec)
        self.car = QgsFileWidget(); self.car.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.car.setFilePath(QSettings().value(CLAVE, os.path.join(os.path.expanduser('~'), 'RedesAP'))); f.addRow('Guardar en', self.car)
        self.inst = QPushButton('Instalar paquetes de Python que faltan'); self.inst.clicked.connect(self.instalar); v.addWidget(self.inst)
        b = QHBoxLayout(); v.addLayout(b)
        self.bot = QPushButton('Generar red actual\nPoblación y cobertura de hoy'); self.bot.clicked.connect(lambda: self.generar('actual')); b.addWidget(self.bot)
        self.pro = QPushButton('Generar red proyectada\nPoblación futura, 100 % de las viviendas'); self.pro.clicked.connect(lambda: self.generar('proyectada')); b.addWidget(self.pro)
        self.txt = QTextBrowser(); v.addWidget(self.txt); v.addWidget(QLabel('Red sintética: es verosímil, no es la red real de la población.'))
        cre = QLabel('Desarrollado por: Ing. MSc. Jorge Ayala Niño de Guzmán'); cre.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cre.setStyleSheet('font-weight: bold; color: #0070a8;'); v.addWidget(cre); self.revisar()

    def poner_crec(self, i):
        c = self.censo.get(self.pob.itemData(i))
        if c is not None: self.cre.setValue(min(max(c, 1), 5))

    def revisar(self):
        m = dependencias.faltan(); self.inst.setVisible(bool(m)); self.activar(not m)
        self.txt.setPlainText(f"Faltan paquetes de Python: {', '.join(m)}.\n\nSe instalarán desde pypi.org en una carpeta propia, sin cambiar los que trae QGIS:\n{dependencias.CARPETA}" if m else '')

    def activar(self, si): self.bot.setEnabled(si); self.pro.setEnabled(si)

    def instalar(self):
        self.txt.setPlainText('Instalando. Puede tardar unos minutos.'); self.inst.setEnabled(False); QCoreApplication.processEvents()
        try: dependencias.instalar(dependencias.faltan()); self.revisar()
        except Exception as e: self.txt.setPlainText(f'No se pudo instalar:\n{e}')
        finally: self.inst.setEnabled(True)

    def generar(self, esc):
        i = self.pob.findText(self.pob.currentText()); cod = self.pob.itemData(i) if i >= 0 else None
        if not cod: self.txt.setPlainText('Elija una población de la lista.'); return
        car = self.car.filePath(); QSettings().setValue(CLAVE, car)
        self.tarea = Tarea(self, (cod, esc, self.met.currentData(), self.den.value(), car, self.per.value(), self.cre.value(), self.dot.value() or None, self.amo.isChecked())); self.archivo = os.path.join(car, f'{cod}_{esc}.gpkg')
        if os.path.exists(self.archivo) and not self.confirmar(): return
        self.activar(False); self.txt.setPlainText('Generando la red. La primera vez descarga los datos del censo.'); QgsApplication.taskManager().addTask(self.tarea)

    def confirmar(self):
        B = QMessageBox.StandardButton
        return QMessageBox.question(self, 'Reemplazar red', f'Ya existe {self.archivo}.\nSi la corrigió a mano, perderá esos cambios. ¿Reemplazarla?', B.Yes | B.No, B.No) == B.Yes

    def terminar(self, t, ok):
        self.activar(True)
        if not ok: self.txt.setPlainText(f'No se pudo generar la red:\n{t.error or "se canceló"}\n\nEl detalle está en el panel Mensajes de registro, pestaña QGenerarRedesAP.'); return
        try:
            from . import capas
            S, C = t.res; capas.guardar(C, self.archivo); L = capas.agregar(self.archivo, f"{S['nombre'].title()} ({S['codigo']} {S['escenario']})"); cv = self.iface.mapCanvas()
            if cv: cv.setExtent(QgsCoordinateTransform(L[0].crs(), cv.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(L[0].extent())); cv.refresh()
        except Exception as e:
            QgsMessageLog.logMessage(traceback.format_exc(), 'QGenerarRedesAP', Qgis.MessageLevel.Critical); self.txt.setPlainText(f'La red se calculó, pero no se pudo cargar:\n{e}'); return
        hoy = S['escenario'] == 'actual'; dem = f"{S['personas_diseno']} habitantes"
        if not hoy: dem += f" ({S['personas']} hoy, {S['periodo_anios']} años, {S['crecimiento_equivalente_pct']} % anual)"
        F = [('Red', 'Actual' if hoy else 'Proyectada'), ('Población de diseño', dem), ('Personas servidas', f"{S['personas_servidas_diseno']} ({S['cobertura_diseno_pct']:g} %)"),
             ('Dotación', f"{S['dotacion_diseno_l_hab_d']} l/hab-d"),
             ('Caudal medio, máx. diario y máx. horario', f"{S['caudal_medio_l_s']}, {S['caudal_max_diario_l_s']} y {S['caudal_max_horario_l_s']} l/s"),
             ('Volumen del tanque', f"{S['volumen_tanque_m3']} m³"), ('Tubería', f"{S['tuberia_km']} km, de {S['diam_min_mm']} a {S['diam_max_mm']} mm"), ('Mallas', S['mallas']),
             ('Presión en hora pico', f"{S['presion_min_m']} a {S['presion_max_m']} m.c.a. (mínimo exigido {S['presion_min_exigida_m']:g})"), ('Presión estática máxima', f"{S['estatica_max_m']} m.c.a."),
             ('Zonas de presión', f"{S['zonas_presion']}, con {S['valvulas_reductoras']} válvulas reductoras"), ('Altura de la torre del tanque', f"{S['torre_tanque_m']} m")]
        h, tabla = '', '<table cellpadding="3">' + ''.join(f'<tr><td>{a}</td><td><b>{b}</b></td></tr>' for a, b in F) + '</table>'
        if S['requiere_zonas_presion']: h += '<p><b>Quedan ' + str(S['nodos_sobre_70']) + ' nodos con más de 70 m.c.a.</b> de presión estática, en tramos que cruzan una hondonada para llegar a un punto alto. Revíselos.</p>'
        if not S['cumple_presion_min']: h += '<p><b>No alcanza la presión mínima</b> en algún nodo. Revíselo.</p>'
        if not hoy and S['crecimiento_pct'] > 3: h += f"<p><b>Crecimiento alto:</b> {S['crecimiento_pct']} % anual al inicio; en el período equivale a {S['crecimiento_equivalente_pct']} % constante. Verifíquelo con datos de la población.</p>"
        if S['enlaces']: h += f"<p><b>Enlaces entre sectores separados:</b> {S['enlaces']}, {S['enlaces_km']} km en línea recta, en fucsia. Su recorrido es supuesto: ajústelo al camino real.</p>"
        if S['personas_sin_tramo'] > .01*S['personas_servidas_diseno']: h += f"<p><b>{S['personas_sin_tramo']:.0f} personas quedaron fuera de la red</b> y del caudal: viven a más de 1 km del resto o en manzanos sin calle. Trácelos aparte.</p>"
        if S['considerar_incendio']: h += '<p>Con más de 10.000 habitantes, la NB 689 pide considerar el caudal contra incendios. No está incluido.</p>'
        self.txt.setHtml(h + tabla + f'<p>Guardado en {self.archivo} y en el archivo .inp de EPANET.</p>')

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
