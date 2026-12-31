"""Conecta los datos de QGIS con el generador. No usa la interfaz, asi que puede correr en segundo plano."""
import os
from qgis.core import QgsApplication, QgsBlockingNetworkRequest, QgsVectorLayer
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

URL = 'https://raw.githubusercontent.com/umayakuy/QGISCenso2024/main/data/poligonos/'
AQUI = os.path.dirname(__file__)

def descargar(nombre):
    d = os.path.join(QgsApplication.qgisSettingsDirPath(), 'QGenerarRedesAP', 'censo'); f = os.path.join(d, nombre)
    if not os.path.exists(f):
        os.makedirs(d, exist_ok=True); r = QgsBlockingNetworkRequest()
        if r.get(QNetworkRequest(QUrl(URL + nombre))) != QgsBlockingNetworkRequest.ErrorCode.NoError:
            raise RuntimeError(f'No se pudo descargar {nombre}: {r.errorMessage()}')
        with open(f + '.tmp', 'wb') as h: h.write(bytes(r.reply().content()))
        os.replace(f + '.tmp', f)
    return f

def _tabla(archivo, cod, campos):
    c = QgsVectorLayer(archivo, 'censo', 'ogr')
    if not c.isValid(): raise RuntimeError('QGIS no pudo abrir el archivo del censo. Se necesita soporte para Parquet (QGIS 3.44 o posterior).')
    c.setSubsetString(f'"COD" LIKE \'{cod}%\'')
    for f in c.getFeatures():
        if str(f['COD']).startswith(cod): yield {k: f[k] for k in campos}, f.geometry()

def cargar(cod):
    import geopandas as gpd, shapely
    agua = {a['COD']: a for a, _ in _tabla(descargar(cod[:4] + '.parquet'), cod, ['COD', 'Agua_Total_V', 'Agua_Caneria_de_red_V'])}
    filas, geo = [], []
    for a, g in _tabla(descargar(cod[:4] + '.geoparquet'), cod, ['COD', 'departamento', 'nombre', 'personas', 'viviendas']):
        w = agua.get(a['COD'])
        if w is None: continue
        filas.append({**a, 'ag': int(w['Agua_Total_V']), 'red': int(w['Agua_Caneria_de_red_V'])}); geo.append(shapely.make_valid(shapely.from_wkb(bytes(g.asWkb()))))
    if not filas: raise RuntimeError(f'No hay manzanos con el código {cod}.')
    g = gpd.GeoDataFrame(filas, geometry=geo, crs=4326); lon = g.total_bounds[0]
    return g.to_crs(32700 + int((lon + 180)//6) + 1)

def generar(cod, escenario, con_ia, densidad, salida, anios=20, crec=None, dotacion=None, amortiguar=True, avisar=lambda t: None):
    """Crea la red. crec en % anual y dotacion actual en l/hab-d; None usa el censo y la NB 689. escenario: actual o proyectada. Devuelve el resumen y las capas (GeoDataFrame)."""
    import numpy as np
    from .redesap import generador as gen, modelo
    avisar('Leyendo los manzanos del censo'); gdf = cargar(cod)
    avisar('Deduciendo calles y leyendo la elevación'); X = gen.preparar(gdf, cod, escenario, anios, crec, dotacion, amortiguar)
    if not any(X['por_mz'].values()): raise RuntimeError('Ningún manzano tiene personas por servir en este escenario.')
    avisar('Trazando la red')
    if con_ia:
        with np.load(os.path.join(AQUI, 'modelo.npz')) as W: T, _ = modelo.trazar_ia(X, dict(W), densidad)
    else: T = gen.trazar(X, densidad)
    avisar('Calculando diámetros y presiones con EPANET')
    return gen.hidraulica(X, T, salida, gpkg=False)
