"""Comprueba el calculo con un caso resuelto a mano y con las perdidas que da EPANET.

python verificar.py
"""
import numpy as np, wntr, tempfile, os
from redesap import generador as gen

def cerca(nombre, x, y, tol):
    ok = abs(x - y) <= tol; print(f"{'OK ' if ok else 'MAL'} {nombre}: {x:.3f}, esperado {y}"); return ok

if __name__ == '__main__':
    # 300 habitantes en los llanos, 20 anios, 2,7 % anual (resuelto en una planilla de diseno)
    D = gen.diseno(300, 'llanos', 20, 2.7); qmd, qmaxd, qmaxh = gen.caudales(D['Pf'], D); v, h = gen.tanque(qmaxd)
    R = [cerca('Poblacion futura', D['Pf'], 511, 0), cerca('Dotacion futura, l/hab-d', D['dot'], 110.49, .01), cerca('Caudal medio, l/s', qmd, .65, .005),
         cerca('Caudal maximo diario, l/s', qmaxd, .98, .005), cerca('Caudal maximo horario, l/s', qmaxh, 2.16, .005), cerca('Tanque, m3', v, 25, 0)]
    with tempfile.TemporaryDirectory() as t:
        for q, d in ((.24, 25), (.9, 50), (2.16, 75), (20, 150)):
            wn = wntr.network.WaterNetworkModel(); wn.options.hydraulic.headloss = 'D-W'; wn.options.time.duration = 0
            wn.add_reservoir('T', base_head=100); wn.add_junction('N', base_demand=q/1000); wn.add_pipe('P', 'T', 'N', 1000, d/1000, gen.RUGOSIDAD/1000)
            x = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=os.path.join(t, 'x')); j = 1000*gen.perdida(q/1000, d/1000)
            R.append(cerca(f'Perdida en {d} mm con {q} l/s, m/km (EPANET)', 100 - float(x.node['head'].iloc[0]['N']), round(j, 3), .03*j))
    raise SystemExit(0 if all(R) else 1)
