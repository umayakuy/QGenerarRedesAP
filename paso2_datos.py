"""Paso 2. Crea el conjunto de entrenamiento: calles de muchas poblaciones y, en cada tramo, si lleva tuberia.

python paso2_datos.py --n 300
python paso2_datos.py --n 300 --corregidas corregidas     suma redes revisadas por una persona

Una red corregida es un .gpkg de los pasos 1 o 4 con la capa "tuberias" editada en QGIS y el mismo nombre
(U204101_actual.gpkg o U204101_proyectada.gpkg). La mitad de las poblaciones se crea con cada escenario.
"""
import argparse, glob, os, pickle, random
from concurrent.futures import ProcessPoolExecutor, as_completed
import geopandas as gpd, numpy as np, pandas as pd, shapely
from redesap import generador as gen, modelo

def muestra(c, dens, escenario, corregida=None):
    X = gen.preparar(gen.cargar(c), c, escenario); G = X['G']; E = list(G.edges)
    if corregida:
        tub = gpd.read_file(corregida, layer='tuberias').to_crs(X['gdf'].crs)
        zona = shapely.buffer(shapely.union_all(tub.geometry.values), 6)
        y = [G.edges[e]['geom'].intersection(zona).length > .5*G.edges[e]['geom'].length for e in E]
        T = {frozenset(e) for e, v in zip(E, y) if v}
        fr = [sum(G.edges[e]['lados'][b] for e in es if frozenset(e) in T)/sum(G.edges[e]['lados'][b] for e in es)
              for b, es in X['por_mz'].items() if es]; dens = float(np.mean(fr))
    else:
        T = gen.trazar(X, dens); y = [T.has_edge(*e) for e in E]
    g = modelo.rasgos(X, dens); g.update(y=np.array(y, np.float32), largo=np.array([G.edges[e]['L'] for e in E]),
                                         cod=c, escenario=escenario, corregida=bool(corregida)); return g

if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--n', type=int, default=300); a.add_argument('--semilla', type=int, default=1); a.add_argument('--corregidas')
    a.add_argument('--procesos', type=int, default=os.cpu_count()); a.add_argument('--salida', default='salida/entrenamiento.pkl'); a = a.parse_args()
    cods = pd.read_csv('datos/poblaciones_candidatas.csv').sample(a.n, random_state=a.semilla).codigo; rnd = random.Random(a.semilla)
    corr = sorted(glob.glob(os.path.join(a.corregidas, '*.gpkg'))) if a.corregidas else []; cc = {os.path.basename(f)[:7] for f in corr}
    if a.corregidas and not corr: raise SystemExit(f'No hay archivos .gpkg en {a.corregidas}')
    al_azar = [(c, rnd.uniform(.3, .9), rnd.choice(gen.ESCENARIOS)) for c in cods]
    tareas = [t for t in al_azar if t[0] not in cc] + [(os.path.basename(f)[:7], 0., 'proyectada' if '_proyectada' in os.path.basename(f) else 'actual', f) for f in corr]
    for f in {t[0][:4] for t in tareas}: gen._archivo(f + '.geoparquet'); gen._archivo(f + '.parquet')
    D, mal = [], []
    with ProcessPoolExecutor(a.procesos) as ex:
        F = {ex.submit(muestra, *t): t[0] for t in tareas}
        for i, f in enumerate(as_completed(F), 1):
            try: D.append(f.result())
            except Exception as e: mal.append(F[f]); print(f'{F[f]}: omitida ({type(e).__name__}: {e})')
            if i % 50 == 0: print(f'{i} de {len(F)}', flush=True)
    D.sort(key=lambda g: (g['cod'], g['corregida'])); os.makedirs(os.path.dirname(a.salida) or '.', exist_ok=True)
    pickle.dump(D, open(a.salida, 'wb'))
    print(f"{len(D)} poblaciones ({sum(g['corregida'] for g in D)} corregidas), {sum(len(g['y']) for g in D)} tramos, "
          f"{100*np.concatenate([g['y'] for g in D]).mean():.0f} % con tuberia; {len(mal)} omitidas. Guardado en {a.salida}")
