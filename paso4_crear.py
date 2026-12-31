"""Paso 4. Crea redes nuevas con el modelo entrenado y las compara con las de reglas.

python paso4_crear.py U204101 --densidad 0.5
"""
import argparse, os, numpy as np, pandas as pd
from redesap import generador as gen, modelo

if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('codigos', nargs='+'); a.add_argument('--densidad', type=float, default=.5)
    a.add_argument('--modelo', default='salida/modelo.npz'); a.add_argument('--salida', default='salida/paso4'); a.add_argument('--escenario', choices=gen.ESCENARIOS, default='proyectada'); a = a.parse_args()
    W = dict(np.load(a.modelo)); R = []
    for c in a.codigos:
        X = gen.preparar(gen.cargar(c), c, a.escenario); T, ag = modelo.trazar_ia(X, W, a.densidad); S, _ = gen.hidraulica(X, T, a.salida)
        T0 = gen.trazar(X, a.densidad); L = lambda es: sum(X['G'].edges[e]['L'] for e in es)
        com = L([e for e in T.edges if T0.has_edge(*e)]); S.update(tramos_agregados_para_conectar=ag, pct_igual_a_reglas=round(100*com/L(T.edges))); R.append(S)
        print(f"{c} {S['nombre']}: {S['tuberia_km']} km, presion {S['presion_min_m']} a {S['presion_max_m']} m.c.a.; "
              f"{S['pct_igual_a_reglas']} % coincide con las reglas, {ag} tramos agregados para conectar")
    pd.DataFrame(R).to_csv(os.path.join(a.salida, 'resumen.csv'), index=False); print('Guardado en', a.salida)
