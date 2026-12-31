"""Busca los paquetes de Python que faltan y los instala en una carpeta propia del perfil de QGIS."""
import importlib.util, os, subprocess, sys
from qgis.core import QgsApplication

CARPETA = os.path.join(QgsApplication.qgisSettingsDirPath(), 'QGenerarRedesAP', 'paquetes')
NECESARIOS = ['numpy', 'scipy', 'pandas', 'shapely', 'pyproj', 'geopandas', 'packaging', 'dateutil', 'pytz', 'networkx', 'six', 'wntr']
EN_PIP = {'dateutil': 'python-dateutil'}

def activar():
    if os.path.isdir(CARPETA) and CARPETA not in sys.path: sys.path.append(CARPETA)   # al final: manda lo que trae QGIS
    importlib.invalidate_caches()

def faltan():
    activar(); return [m for m in NECESARIOS if importlib.util.find_spec(m) is None]

def _python():
    """En Windows sys.executable es qgis.exe; el interprete esta en la carpeta de Python."""
    for f in (os.path.join(sys.exec_prefix, 'python.exe'), os.path.join(sys.exec_prefix, 'python3.exe'),
              os.path.join(sys.exec_prefix, 'bin', 'python3'), sys.executable):
        if os.path.exists(f) and 'qgis' not in os.path.basename(f).lower(): return f
    raise RuntimeError('No se encontró el intérprete de Python de QGIS.')

def instalar(paquetes):
    os.makedirs(CARPETA, exist_ok=True)
    # --no-deps: no duplica ni reemplaza numpy, pandas y demas paquetes que trae QGIS
    cmd = [_python(), '-m', 'pip', 'install', '--no-deps', '--upgrade', '--target', CARPETA] + [EN_PIP.get(p, p) for p in paquetes]
    kw = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout)[-1500:])
    activar()
