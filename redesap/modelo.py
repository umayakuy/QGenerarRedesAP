"""Red neuronal de grafos (GNN) que decide por que calles pasa la tuberia.

Cada tramo de calle intercambia informacion con los tramos de sus cruces y con los
tramos que rodean los mismos manzanos. Se entrena con PyTorch (paso 3); para usarla
basta NumPy, de modo que QGIS no necesita instalar PyTorch.
"""
import numpy as np, networkx as nx
from .generador import arbol

RASGOS = ['log_largo', 'calle_perimetral', 'lados_servidos', 'log_personas_servidas', 'parte_max_del_frente',
          'parte_min_del_frente', 'altura_relativa', 'pendiente', 'distancia_al_tanque', 'manzanos_aguas_abajo',
          'grado_a', 'grado_b', 'densidad']

def rasgos(X, densidad):
    """Grafo -> matriz de rasgos por tramo e indices tramo-cruce y tramo-manzano."""
    G, por_mz, serv = X['G'], X['por_mz'], X['serv']; E = list(G.edges); ix = {frozenset(e): i for i, e in enumerate(E)}
    dist, path = nx.single_source_dijkstra(G, X['raiz'], weight='w'); dmax = max(dist.values()) or 1
    paso = np.zeros(len(E))
    for es in por_mz.values():
        if es:
            n = min((n for e in es for n in e), key=dist.get)
            for a, b in zip(path[n], path[n][1:]): paso[ix[frozenset((a, b))]] += 1
    fr = {b: sum(G.edges[e]['lados'][b] for e in es) for b, es in por_mz.items()}
    F, tm = [], []; zmed = np.median(X['z'])
    for i, (a, b) in enumerate(E):
        d = G.edges[a, b]; s = [k for k in d['lados'] if k in fr and d['lados'][k] > 5]
        tm += [(i, k) for k in d['lados'] if k >= 0 and d['lados'][k] > 5]
        p = [d['lados'][k]/fr[k] for k in s]; za, zb = G.nodes[a]['z'], G.nodes[b]['z']
        ga, gb = sorted((G.degree(a), G.degree(b)))
        F.append([np.log(d['L'] + 1), -1 in d['lados'], len(s)/2, np.log1p(sum(serv[k]*q for k, q in zip(s, p))),
                  max(p, default=0), min(p, default=0), (za + zb)/2 - zmed, abs(za - zb)/max(d['L'], 1),
                  (dist[a] + dist[b])/2/dmax, np.log1p(paso[i]), ga, gb, densidad])
    return dict(x=np.array(F, np.float32), cruces=np.array(E, np.int64).reshape(-1, 2),
                tm=np.array(tm, np.int64).reshape(-1, 2), n_cruces=len(G), n_mz=len(serv))

# ---- Uso con NumPy ----------------------------------------------------------
def _media(v, i, n):
    s = np.zeros((n, v.shape[1]), v.dtype); np.add.at(s, i, v); return s/np.maximum(np.bincount(i, minlength=n), 1)[:, None]

def predecir(W, g):
    """Probabilidad de que cada tramo lleve tuberia. W: pesos guardados por el paso 3."""
    relu = lambda a: np.maximum(a, 0); lin = lambda n, a: a @ W[n + '.weight'].T + W[n + '.bias']
    h = relu(lin('ent', (g['x'] - W['media'])/W['desv'])); a, b = g['cruces'].T; t, m = g['tm'].T
    for k in range(int(W['capas'])):
        c = _media(np.vstack([h, h]), np.concatenate([a, b]), g['n_cruces'])
        z = _media(_media(h[t], m, g['n_mz'])[m], t, len(h))
        h = h + lin(f'sal.{k}', relu(lin(f'men.{k}', np.hstack([h, c[a] + c[b], np.abs(c[a] - c[b]), z]))))
    return 1/(1 + np.exp(-lin('fin', h)[:, 0]))

def trazar_ia(X, W, densidad=0.5, corte=0.5):
    """Trazado con el modelo. Devuelve la red y cuantos tramos hubo que agregar para que sea conexa."""
    G = X['G']; p = predecir(W, rasgos(X, densidad)); E = list(G.edges)
    for e, q in zip(E, p): G.edges[e]['p'] = float(q); G.edges[e]['wia'] = G.edges[e]['L']*(1.01 - float(q))
    T = arbol(G, X['por_mz'], X['raiz'], 'wia'); agregados = sum(G.edges[e]['p'] < corte for e in T.edges)
    H = nx.Graph(T.edges); H.add_node(X['raiz']); H.add_edges_from(e for e, q in zip(E, p) if q >= corte)
    return H.subgraph(nx.node_connected_component(H, X['raiz'])).copy(), agregados
