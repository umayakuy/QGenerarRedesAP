"""Guarda las capas en un GeoPackage y las agrega al proyecto con estilo."""
import os
from qgis.PyQt.QtCore import QMetaType
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsFeature, QgsField, QgsFields, QgsGeometry,
    QgsGraduatedSymbolRenderer, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol, QgsProject, QgsProperty, QgsProviderRegistry, QgsRendererRange,
    QgsSingleSymbolRenderer, QgsSymbolLayer, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)

ORDEN = ['manzanos', 'calles', 'tuberias', 'nodos', 'valvulas', 'tanque']

def guardar(capas, archivo):
    if os.path.exists(archivo):
        for c in list(QgsProject.instance().mapLayers().values()):
            if os.path.abspath(c.source().split('|')[0]) == os.path.abspath(archivo): QgsProject.instance().removeMapLayer(c.id())
        raiz = QgsProject.instance().layerTreeRoot()          # grupo vacio de la version anterior
        for g in raiz.children():
            if g.nodeType() == g.NodeType.NodeGroup and g.name().endswith('(' + os.path.basename(archivo)[:-5].replace('_', ' ') + ')') and not g.children(): raiz.removeChildNode(g)
    for i, n in enumerate(n for n in ORDEN if n in capas):
        g = capas[n]; crs = QgsCoordinateReferenceSystem(f'EPSG:{g.crs.to_epsg()}'); campos = QgsFields(); col = [c for c in g.columns if c != 'geometry']
        for c in col:
            k = g[c].dtype.kind; campos.append(QgsField(c, QMetaType.Type.Double if k == 'f' else QMetaType.Type.LongLong if k in 'iu' else QMetaType.Type.QString))
        tipo = {'manzanos': QgsWkbTypes.Type.MultiPolygon, 'calles': QgsWkbTypes.Type.LineString, 'tuberias': QgsWkbTypes.Type.LineString}.get(n, QgsWkbTypes.Type.Point)
        o = QgsVectorFileWriter.SaveVectorOptions(); o.driverName = 'GPKG'; o.layerName = n
        A = QgsVectorFileWriter.ActionOnExistingFile; o.actionOnExistingFile = A.CreateOrOverwriteLayer if i else A.CreateOrOverwriteFile
        w = QgsVectorFileWriter.create(archivo, campos, tipo, crs, QgsCoordinateTransformContext(), o)
        if w.hasError() != QgsVectorFileWriter.WriterError.NoError: raise RuntimeError(f'No se pudo guardar {archivo}: {w.errorMessage()}')
        for fila, geo in zip(g[col].itertuples(index=False), g.geometry):
            f = QgsFeature(campos); f.setAttributes([None if v != v else v.item() if hasattr(v, 'item') else v for v in fila])
            q = QgsGeometry(); q.fromWkb(geo.wkb)
            if n == 'manzanos': q.convertToMultiType()
            f.setGeometry(q); w.addFeature(f)
        del w

# Cobertura = viviendas con caneria de red / viviendas con dato de agua. De blanco (0 %) a azul solido (100 %).
COBERTURA = [(0, 0, '#ffffff', '0 %'), (0, 20, '#dce8f9', 'hasta 20 %'), (20, 40, '#b3cef2', '20 a 40 %'), (40, 60, '#86b0ea', '40 a 60 %'),
             (60, 80, '#5690e1', '60 a 80 %'), (80, 99.95, '#2b70d6', '80 a menos de 100 %'), (99.95, 100, '#0047ab', '100 %')]

def _manzanos(c):
    borde = {'outline_color': '#8a8a8a', 'outline_width': '0.15'}
    R = [QgsRendererRange(-1, -1, QgsFillSymbol.createSimple({'color': '#8a8a8a', 'style': 'b_diagonal', **borde}), 'Sin dato de agua')]
    R += [QgsRendererRange(a, b, QgsFillSymbol.createSimple({'color': col, **borde}), t) for a, b, col, t in COBERTURA]
    c.setRenderer(QgsGraduatedSymbolRenderer('coalesce("cobertura_pct", -1)', R))

def _pintar(c, n):
    if n == 'manzanos': _manzanos(c); return
    if n == 'calles': s = QgsLineSymbol.createSimple({'color': '#b5b5b5', 'width': '0.2', 'line_style': 'dash'})
    elif n == 'tanque': s = QgsMarkerSymbol.createSimple({'name': 'triangle', 'color': '#c4401c', 'outline_color': '#ffffff', 'size': '5'})
    elif n == 'valvulas':
        s = QgsMarkerSymbol.createSimple({'name': 'diamond', 'color': '#00a676', 'outline_color': '#ffffff', 'size': '4'})
        s.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.PropertyFillColor, QgsProperty.fromExpression('if("tipo" = \'cerrada\', \'#222222\', \'#00a676\')'))
    elif n == 'tuberias':
        s = QgsLineSymbol.createSimple({'color': '#1a1a1a', 'width': '0.6'})
        s.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.PropertyStrokeWidth, QgsProperty.fromExpression('coalesce("diam_mm", 38) / 70 + 0.2'))
        s.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.PropertyStrokeColor, QgsProperty.fromExpression('if("tipo" = \'calle\', \'#1a1a1a\', \'#d1006c\')'))
    else:
        R = []
        for a, b, col, t in ((-1e4, 5, '#d00000', 'menos de 5'), (5, 30, '#fff3b0', '5 a 30'), (30, 50, '#f9c74f', '30 a 50'), (50, 70, '#f3722c', '50 a 70'), (70, 1e4, '#8e24aa', 'más de 70')):
            R.append(QgsRendererRange(a, b, QgsMarkerSymbol.createSimple({'color': col, 'outline_color': '#333333', 'size': '2'}), t + ' m.c.a.'))
        c.setRenderer(QgsGraduatedSymbolRenderer('round("presion_m", 1)', R)); return
    c.setRenderer(QgsSingleSymbolRenderer(s))

def agregar(archivo, titulo):
    grupo = QgsProject.instance().layerTreeRoot().insertGroup(0, titulo); R = []
    hay = {x.name() for x in QgsProviderRegistry.instance().providerMetadata('ogr').querySublayers(archivo)}
    for n in ORDEN:
        if n not in hay: continue
        c = QgsVectorLayer(f'{archivo}|layername={n}', n, 'ogr')
        if not c.isValid(): raise RuntimeError(f'QGIS no pudo abrir la capa {n}.')
        _pintar(c, n); QgsProject.instance().addMapLayer(c, False); grupo.insertLayer(0, c); R.append(c)
    return R
