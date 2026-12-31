"""Paso 1. Crea redes con reglas y las guarda para EPANET (.inp) y QGIS (.gpkg).

python paso1_generar.py U204101 U707304            poblaciones por codigo
python paso1_generar.py --n 10 --densidad 0.7      diez al azar, con red mas densa
"""
import argparse, os, pandas as pd
from redesap import generador as gen

if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('codigos', nargs='*'); a.add_argument('--n', type=int, default=3); a.add_argument('--semilla', type=int, default=1)
    a.add_argument('--densidad', type=float, default=gen.FRENTE); a.add_argument('--salida', default='salida/paso1'); a.add_argument('--escenario', choices=gen.ESCENARIOS, default='proyectada'); a = a.parse_args()
    lista = pd.read_csv('datos/poblaciones_candidatas.csv')
    cods = a.codigos or list(lista.sample(a.n, random_state=a.semilla).codigo)
    R = []
    for c in cods:
        X = gen.preparar(gen.cargar(c), c, a.escenario); S, _ = gen.hidraulica(X, gen.trazar(X, a.densidad), a.salida); R.append(S)
        print(f"{c} {S['nombre']}: {S['tuberia_km']} km de tuberia, presion {S['presion_min_m']} a {S['presion_max_m']} m.c.a.")
    pd.DataFrame(R).to_csv(os.path.join(a.salida, 'resumen.csv'), index=False); print('Guardado en', a.salida)
