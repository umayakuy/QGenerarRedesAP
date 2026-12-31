"""Guarda las capas en un GeoPackage y las agrega al proyecto con estilo."""
import os
from qgis.PyQt.QtCore import QMetaType
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsFeature, QgsField, QgsFields, QgsGeometry,
    QgsGraduatedSymbolRenderer, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol, QgsProject, QgsProperty, QgsRendererRange,
    QgsSingleSymbolRenderer, QgsSymbolLayer, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)

ORDEN = ['manzanos', 'calles', 'tuberias', 'nodos', 'tanque']

def guardar(capas, archivo):
    if os.path.exists(archivo):
        for c in list(QgsProject.instance().mapLayers().values()):
            if os.path.abspath(c.source().split('|')[0]) == os.path.abspath(archivo): QgsProject.instance().removeMapLayer(c.id())
        raiz = QgsProject.instance().layerTreeRoot()          # grupo vacio de la version anterior
        for g in raiz.children():
            if g.nodeType() == g.NodeType.NodeGroup and g.name().endswith(f'({os.path.basename(archivo)[:7]})') and not g.children(): raiz.removeChildNode(g)
    for i, n in enumerate(ORDEN):
        g = capas[n]; crs = QgsCoordinateReferenceSystem(f'EPSG:{g.crs.to_epsg()}'); campos = QgsFields(); col = [c for c in g.columns if c != 'geometry']
        for c in col:
            k = g[c].dtype.kind; campos.append(QgsField(c, QMetaType.Type.Double if k == 'f' else QMetaType.Type.LongLong if k in 'iu' else QMetaType.Type.QString))
        tipo = {'manzanos': QgsWkbTypes.Type.MultiPolygon, 'calles': QgsWkbTypes.Type.LineString, 'tuberias': QgsWkbTypes.Type.LineString}.get(n, QgsWkbTypes.Type.Point)
        o = QgsVectorFileWriter.SaveVectorOptions(); o.driverName = 'GPKG'; o.layerName = n
        A = QgsVectorFileWriter.ActionOnExistingFile; o.actionOnExistingFile = A.CreateOrOverwriteLayer if i else A.CreateOrOverwriteFile
        w = QgsVectorFileWriter.create(archivo, campos, tipo, crs, QgsCoordinateTransformContext(), o)
        if w.hasError() != QgsVectorFileWriter.WriterError.NoError: raise RuntimeError(f'No se pudo guardar {archivo}: {w.errorMessage()}')
        for fila, geo in zip(g[col].itertuples(index=False), g.geometry):
            f = QgsFeature(campos); f.setAttributes([v.item() if hasattr(v, 'item') else v for v in fila])
            q = QgsGeometry(); q.fromWkb(geo.wkb)
            if n == 'manzanos': q.convertToMultiType()
            f.setGeometry(q); w.addFeature(f)
        del w

def _pintar(c, n):
    if n == 'manzanos': s = QgsFillSymbol.createSimple({'color': '#e3e3e3', 'outline_color': '#ffffff', 'outline_width': '0.2'})
    elif n == 'calles': s = QgsLineSymbol.createSimple({'color': '#b5b5b5', 'width': '0.2', 'line_style': 'dash'})
    elif n == 'tanque': s = QgsMarkerSymbol.createSimple({'name': 'triangle', 'color': '#c4401c', 'outline_color': '#ffffff', 'size': '5'})
    elif n == 'tuberias':
        s = QgsLineSymbol.createSimple({'color': '#1f4e79', 'width': '0.6'})
        s.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.PropertyStrokeWidth, QgsProperty.fromExpression('coalesce("diam_mm", 38) / 70'))
    else:
        R = []
        for a, b, col, t in ((-1e4, 10, '#c4401c', 'menos de 10'), (10, 30, '#9ecae1', '10 a 30'), (30, 50, '#4292c6', '30 a 50'), (50, 70, '#084594', '50 a 70'), (70, 1e4, '#e6a817', 'más de 70')):
            R.append(QgsRendererRange(a, b, QgsMarkerSymbol.createSimple({'color': col, 'outline_color': '#333333', 'size': '2'}), t + ' m.c.a.'))
        c.setRenderer(QgsGraduatedSymbolRenderer('round("presion_m", 1)', R)); return
    c.setRenderer(QgsSingleSymbolRenderer(s))

def agregar(archivo, titulo):
    grupo = QgsProject.instance().layerTreeRoot().insertGroup(0, titulo); R = []
    for n in ORDEN:
        c = QgsVectorLayer(f'{archivo}|layername={n}', n, 'ogr')
        if not c.isValid(): raise RuntimeError(f'QGIS no pudo abrir la capa {n}.')
        _pintar(c, n); QgsProject.instance().addMapLayer(c, False); grupo.insertLayer(0, c); R.append(c)
    return R
