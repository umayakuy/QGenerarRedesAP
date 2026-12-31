"""Generador por reglas de redes de agua potable sinteticas a partir de manzanos censales.

preparar()    manzanos -> calles, elevacion, poblacion servida y tanque supuesto
trazar()      reglas: por que calles pasa la tuberia
hidraulica()  demanda, diametros y presiones con EPANET
"""
import os, tempfile, urllib.request, warnings
import numpy as np, pandas as pd, geopandas as gpd, shapely, networkx as nx, pyproj, wntr
from scipy.spatial import Voronoi, cKDTree
from shapely.ops import substring
warnings.filterwarnings('ignore', message='Changing the headloss formula')      # aviso de WNTR: la rugosidad ya va en mm

# ---- Criterios de diseno (editar aqui) ---------------------------------------
# NB 689, Tabla 2.2: dotacion media diaria minima y maxima, l/hab-d, segun la poblacion del proyecto
TOPES = [500, 2000, 5000, 20000, 100000, np.inf]
DOTACION = {'altiplano': [(30, 50), (30, 70), (50, 80), (80, 100), (100, 150), (150, 200)],
            'valles': [(50, 70), (50, 90), (70, 100), (100, 140), (150, 200), (200, 250)],
            'llanos': [(70, 90), (70, 110), (90, 120), (120, 180), (200, 250), (250, 350)]}
DOT_RANGO = 0.75              # posicion dentro del rango (planilla de diseno: 100 en 70 a 110)
DOT_CREC = 0.005              # aumento anual de la dotacion (NB 689: 0,5 a 2 %; planilla: 0,5 %)
ANIOS = 20                    # periodo de diseno (planilla)
CREC = 2.7                    # % anual si el municipio no tiene dato del censo (planilla)
CREC_MIN = 1.                 # % anual: NB 689 2.3.1 lo pide como minimo si el indice es negativo; aqui tambien si es menor a 1
CREC_MAX = 5.                 # % anual, tope inicial de criterio propio: hay municipios con 16 % entre censos
CREC_LARGO = 3.               # % anual; una tasa mayor baja en linea recta hasta este valor al final del periodo (criterio propio, NB 689 2.3.1.3)
K1 = 1.5                      # NB 689: 1,20 a 1,50
K2 = [(2000, 2.2), (10000, 2.0), (100000, 1.8), (np.inf, 1.5)]     # NB 689, Tabla 2.3: el mayor de cada clase
P_MIN = [(2000, 5.), (10000, 10.), (np.inf, 13.)]                  # m.c.a., NB 689 9.5.5, con el tanque en su nivel minimo
P_EST_MAX = 70.               # m.c.a., NB 689 9.5.5, con el tanque en su nivel maximo
V_MAX = 2.0                   # m/s, NB 689 9.5.6
J_MAX = 0.010                 # perdida unitaria m/m, valor preferente de NB 689 9.5.8
DIAM = [25, 40, 50, 75, 100, 150, 200, 250, 300, 400]              # mm
D_MIN = [(2000, 25), (20000, 40), (np.inf, 50)]                    # mm, NB 689 9.5.7: 1", 1 1/2" y 2"
RUGOSIDAD = 0.007             # mm, PVC, Darcy-Weisbach (planilla)
C_REG, H_RES = 0.25, 4.       # tanque: regulacion = 25 % del consumo maximo diario; reserva = 4 horas (planilla)
INCENDIO = 10000              # habitantes desde los que NB 689 pide considerar el caudal contra incendios
ESCENARIOS = ('actual', 'proyectada')          # actual: poblacion y cobertura de hoy; proyectada: poblacion futura y 100 % de las viviendas
FRENTE = 0.5                  # fraccion del perimetro con calle que debe tener tuberia (densidad de la red)
RADIO_TANQUE = 300.           # m alrededor de la poblacion donde se busca el punto mas alto
ENLACE_MAX = 1000.            # m, largo maximo del enlace entre sectores separados de una poblacion (criterio propio)
PESO_BORDE = 1.5              # penaliza la calle perimetral supuesta
HOLGURA = 15.                 # m que se suman a la presion minima al fijar la carga de una valvula reductora

def _clase(tabla, p): return next(v for t, v in tabla if p <= t)

def crecimiento(cod):
    """Crecimiento anual del municipio entre los censos 2012 y 2024, en %, entre CREC_MIN y CREC_MAX."""
    d = os.path.dirname(os.path.abspath(__file__))
    for f in (os.path.join(d, '..', 'datos', 'poblaciones_candidatas.csv'), os.path.join(d, '..', 'poblaciones_candidatas.csv')):
        if os.path.exists(f):
            t = pd.read_csv(f, usecols=['codigo', 'crecimiento_pct']).set_index('codigo').crecimiento_pct
            if cod in t.index and t[cod] == t[cod]: return float(np.clip(t[cod], CREC_MIN, CREC_MAX))
    return CREC

def poblacion_futura(P0, anios, crec, amortiguar=True):
    """Metodo geometrico, anio por anio. Si crec pasa de CREC_LARGO y se amortigua, la tasa baja en linea recta hasta CREC_LARGO."""
    baja = max(crec - CREC_LARGO, 0.) if amortiguar else 0.
    return round(P0*float(np.prod([1 + (crec - baja*(t + .5)/anios)/100 for t in range(anios)])))

def diseno(P0, zn, anios=ANIOS, crec=CREC, dotacion=None, amortiguar=True):
    """Poblacion futura, dotacion, coeficientes y limites de presion y diametro segun NB 689."""
    Pf = poblacion_futura(P0, anios, crec, amortiguar); a, b = DOTACION[zn][int(np.searchsorted(TOPES, Pf))]
    d0 = float(dotacion or a + DOT_RANGO*(b - a))
    eq = 100*((poblacion_futura(1e6, anios, crec, amortiguar)/1e6)**(1/anios) - 1) if anios else crec
    return dict(anios=anios, crec=crec, crec_eq=eq, Pf=Pf, dot0=d0, dot=d0*(1 + DOT_CREC)**anios, k1=K1, k2=_clase(K2, Pf),
                p_min=_clase(P_MIN, Pf), d_min=_clase(D_MIN, Pf))

def caudales(personas, D):
    """Caudal medio diario, maximo diario y maximo horario, l/s."""
    q = personas*D['dot']/86400; return q, q*D['k1'], q*D['k1']*D['k2']

def tanque(qmaxd):
    """Volumen (m3, multiplo de 5) y altura de agua (m) para un caudal maximo diario en l/s."""
    v = max(C_REG*qmaxd*86.4, H_RES*qmaxd*3.6); v = 5*max(int(np.ceil(v/5 - 1e-9)), 1)
    return v, 1.5 if v <= 50 else 2.5 if v <= 200 else 3.5       # altura: criterio propio, parecido a la planilla

def zona(z):                  # criterio propio por altitud
    return 'altiplano' if z >= 3300 else 'valles' if z >= 1000 else 'llanos'

# ---- Calles -----------------------------------------------------------------
def segmentos_calle(u, paso=4., ancho=40., borde=6.):
    un = shapely.union_all(u)
    clos = shapely.buffer(shapely.buffer(un, ancho/2, quad_segs=4), -ancho/2 + 2*borde, quad_segs=4)
    ring = [p.exterior for p in shapely.get_parts(clos) if not p.is_empty]
    P, I = [], []
    for k, l in [*enumerate(shapely.boundary(x) for x in u), *((-1, r) for r in ring)]:
        c = shapely.get_coordinates(shapely.segmentize(l, paso)); P.append(c); I.append(np.full(len(c), k))
    P, I = np.vstack(P), np.concatenate(I); o = P.mean(0)
    Q, ix = np.unique(np.round(P - o, 2), axis=0, return_index=True); I = I[ix]
    v = Voronoi(Q); rp = v.ridge_points; rv = np.array(v.ridge_vertices)
    d = np.linalg.norm(Q[rp[:, 0]] - Q[rp[:, 1]], axis=1)
    ok = (I[rp[:, 0]] != I[rp[:, 1]]) & (rv.min(1) >= 0) & (d <= ancho)
    return v.vertices + o, rv[ok], I[rp[ok]]

def unir_sectores(G, u):
    """Une los sectores sin calles en comun con enlaces rectos y cortos, hasta ENLACE_MAX, que evitan pasar por dentro de manzanos."""
    C = sorted((sorted(c, key=str) for c in nx.connected_components(G)), key=len, reverse=True); P = [np.array([G.nodes[n]['xy'] for n in c]) for c in C]
    A = [cKDTree(p) for p in P]; K = nx.Graph(); K.add_nodes_from(range(len(C))); arb = shapely.STRtree(u)
    for i in range(len(C)):
        for j in range(i + 1, len(C)):
            d, k = A[i].query(P[j], k=min(8, len(P[i]))); d = d.reshape(len(P[j]), -1); k = k.reshape(d.shape)
            if d.min() > ENLACE_MAX: continue
            m, q = np.unravel_index(np.argsort(d, axis=None)[:200], d.shape); ln = shapely.linestrings(np.stack([P[i][k[m, q]], P[j][m]], 1))
            f, h = arb.query(ln, predicate='intersects'); den = np.bincount(f, shapely.length(shapely.intersection(ln[f], u[h])), len(ln))
            c = np.where(d[m, q] <= ENLACE_MAX, d[m, q] + 4*den, np.inf); t = int(np.argmin(c))
            K.add_edge(i, j, weight=float(c[t]), e=(C[i][k[m[t], q[t]]], C[j][m[t]]))
    for *_, d in nx.minimum_spanning_edges(K, data=True):
        a, b = d['e']; ln = shapely.LineString([G.nodes[a]['xy'], G.nodes[b]['xy']])
        G.add_edge(a, b, L=ln.length, geom=ln, lados={}, w=ln.length*PESO_BORDE, enlace=True)

def grafo_calles(u, fusion=9., espuela=25.):
    """Grafo con nodos en cruces; cada arista guarda su linea y los manzanos a cada lado."""
    V, rv, lados = segmentos_calle(u)
    g = nx.Graph()
    for (a, b), s in zip(rv, lados):
        if a != b: g.add_edge(int(a), int(b), lados=set(map(int, s)))
    for a, b, d in g.edges(data=True): d['L'] = float(np.linalg.norm(V[a] - V[b]))
    def cadenas(g):
        fin = {n for n in g if g.degree(n) != 2}
        for c in nx.connected_components(g):      # sector que es un solo anillo, sin cruces
            if not fin & c: fin.add(min(c))
        vistos, out = set(), []
        for n in fin:
            for m in g[n]:
                if frozenset((n, m)) in vistos: continue
                c = [n, m]; vistos.add(frozenset((n, m)))
                while c[-1] not in fin:
                    s = [x for x in g[c[-1]] if x != c[-2]][0]; vistos.add(frozenset((c[-1], s))); c.append(s)
                out.append(c)
        return out
    for _ in range(3):        # quita espuelas cortas
        for c in cadenas(g):
            L = sum(g[a][b]['L'] for a, b in zip(c, c[1:]))
            t = [n for n in (c[0], c[-1]) if g.degree(n) == 1]
            if t and L < espuela: g.remove_edges_from(list(zip(c, c[1:])))
        g.remove_nodes_from(list(nx.isolates(g)))
    ch = cadenas(g)
    fin = sorted({n for c in ch for n in (c[0], c[-1])}); xy = V[fin]
    uf = nx.utils.UnionFind(range(len(fin)))      # fusiona cruces muy cercanos
    for a, b in cKDTree(xy).query_pairs(fusion): uf.union(a, b)
    rep = {fin[i]: uf[i] for i in range(len(fin))}
    cen = {r: xy[[i for i in range(len(fin)) if uf[i] == r]].mean(0) for r in set(rep.values())}
    G = nx.Graph()
    for r, p in cen.items(): G.add_node(r, xy=tuple(p))
    for c in ch:
        a, b = rep[c[0]], rep[c[-1]]
        sides = [g[x][y]['lados'] for x, y in zip(c, c[1:])]
        lad = {k: sum(g[x][y]['L'] for (x, y), s in zip(zip(c, c[1:]), sides) if k in s) for k in set().union(*sides)}
        pts = np.vstack([[cen[a]], V[c[1:-1]].reshape(-1, 2), [cen[b]]])
        if a == b:
            if sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)) < 40: continue
            m = len(pts)//2; k = ('m', len(G)); G.add_node(k, xy=tuple(pts[m]))   # lazo: parte en dos
            piezas = [(a, k, pts[:m+1]), (k, b, pts[m:])]
        else: piezas = [(a, b, pts)]
        for p, q, x in piezas:
            if G.has_edge(p, q):                    # calles paralelas: nodo intermedio
                k = ('m', len(G)); m = len(x)//2
                if len(x) < 3: continue
                G.add_node(k, xy=tuple(x[m])); parts = [(p, k, x[:m+1]), (k, q, x[m:])]
            else: parts = [(p, q, x)]
            for s, t, y in parts:
                ln = shapely.simplify(shapely.LineString(y), 1.0)
                f = ln.length / max(shapely.LineString(pts).length, 1e-6)
                G.add_edge(s, t, L=ln.length, geom=ln, lados={k_: v_*min(f, 1) for k_, v_ in lad.items()},
                           w=ln.length*(PESO_BORDE if -1 in lad else 1.))
    G.remove_nodes_from(list(nx.isolates(G))); unir_sectores(G, u)
    G = G.subgraph(max(nx.connected_components(G), key=len)).copy()
    return nx.convert_node_labels_to_integers(G)

# ---- Elevacion --------------------------------------------------------------
def _recorte(urls, w, s, e, n):
    """Lee y une los mosaicos. Usa GDAL (viene con QGIS) o, si no esta, rasterio."""
    try: from osgeo import gdal
    except ImportError: gdal = None
    if gdal:
        gdal.SetConfigOption('GDAL_DISABLE_READDIR_ON_OPEN', 'EMPTY_DIR')
        fuentes = [d for d in map(gdal.Open, urls) if d]
        if len(fuentes) < len(urls): raise RuntimeError('No se pudo descargar la elevacion (Copernicus). Revise la conexion a internet.')
        d = gdal.Translate('', gdal.BuildVRT('', fuentes), format='MEM', projWin=(w, n, e, s))
        g = d.GetGeoTransform(); return d.ReadAsArray(), (g[0], g[1], g[3], g[5])
    import rasterio
    from rasterio.merge import merge
    os.environ['GDAL_DISABLE_READDIR_ON_OPEN'] = 'EMPTY_DIR'
    a, t = merge([rasterio.open(u) for u in urls], bounds=(w, s, e, n)); return a[0], (t.c, t.a, t.f, t.e)

class DEM:
    """Copernicus GLO-30 (AWS). Es modelo de superficie: incluye arboles y techos."""
    def __init__(s, crs, box):
        from scipy.ndimage import gaussian_filter
        s.t = pyproj.Transformer.from_crs(crs, 4326, always_xy=True)
        x, y = s.t.transform([box[0], box[2], box[0], box[2]], [box[1], box[3], box[3], box[1]])
        w, e, so, n = min(x)-.004, max(x)+.004, min(y)-.004, max(y)+.004
        r = []
        for la in range(int(np.floor(so)), int(np.floor(n))+1):
            for lo in range(int(np.floor(w)), int(np.floor(e))+1):
                k = f"Copernicus_DSM_COG_10_{'S' if la < 0 else 'N'}{abs(la):02d}_00_{'W' if lo < 0 else 'E'}{abs(lo):03d}_00_DEM"
                r.append(f'/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{k}/{k}.tif')
        a, s.T = _recorte(r, w, so, e, n); s.a = gaussian_filter(a.astype(float), 1.)
    def __call__(s, x, y):
        from scipy.ndimage import map_coordinates
        lo, la = s.t.transform(np.atleast_1d(x), np.atleast_1d(y)); x0, dx, y0, dy = s.T
        c, r = (np.array(lo) - x0)/dx, (np.array(la) - y0)/dy
        return map_coordinates(s.a, [np.array(r)-.5, np.array(c)-.5], order=1, mode='nearest')

# ---- Trazado ----------------------------------------------------------------
def aristas_por_manzano(G, servidos):
    return {b: [(p, q) for p, q, d in G.edges(data=True) if d['lados'].get(b, 0) > 5] for b in servidos}

def arbol(G, por_mz, raiz, peso):
    """Une cada vez el manzano mas cercano a la red, hasta tocarlos todos."""
    T = nx.Graph(); T.add_node(raiz)
    falta = {b for b in por_mz if por_mz[b]}
    while falta:
        dist, path = nx.multi_source_dijkstra(G, set(T), weight=peso)
        b, e = min(((b, e) for b in falta for e in por_mz[b]), key=lambda t: min(dist[t[1][0]], dist[t[1][1]]) + G.edges[t[1]][peso])
        n = min(e, key=dist.get)
        nx.add_path(T, path[n]); T.add_edge(*e)
        falta = {b for b in falta if not any(T.has_edge(*e) for e in por_mz[b])}
    return T

def trazar(X, frente_min=FRENTE):
    """Trazado por reglas. frente_min regula la densidad: mas alto, mas tuberia y mas mallas."""
    G, por_mz = X['G'], X['por_mz']; T = arbol(G, por_mz, X['raiz'], 'w')
    def frente(b): return sum(G.edges[e]['lados'][b] for e in por_mz[b] if T.has_edge(*e)) / sum(G.edges[e]['lados'][b] for e in por_mz[b])
    for b in por_mz:          # completa el frente de cada manzano; aqui aparecen las mallas
        while por_mz[b] and frente(b) < frente_min:
            c = [e for e in por_mz[b] if not T.has_edge(*e) and (e[0] in T or e[1] in T)]
            if not c: break
            T.add_edge(*max(c, key=lambda e: ((e[0] in T) + (e[1] in T), -G.edges[e]['w'])))
    return T

def preparar(gdf, cod, escenario='proyectada', anios=ANIOS, crec=None, dotacion=None, amortiguar=True):
    """gdf: manzanos en UTM con personas, ag (viviendas con dato), red (con caneria). escenario: ver ESCENARIOS."""
    if escenario not in ESCENARIOS: raise ValueError(f'Escenario desconocido: {escenario}')
    if escenario == 'actual': anios = 0
    u = gdf.geometry.values; G = grafo_calles(np.array(u, dtype=object))
    xy = np.array([G.nodes[n]['xy'] for n in G]); box = shapely.total_bounds(np.array(u, dtype=object))
    R = RADIO_TANQUE; dem = DEM(gdf.crs, (box[0]-R, box[1]-R, box[2]+R, box[3]+R))
    z = dem(xy[:, 0], xy[:, 1])
    for n in G: G.nodes[n]['z'] = float(z[n])
    # poblacion servida y demanda
    pers = gdf.personas.values.astype(float); red = gdf.red.values; ag = gdf.ag.values
    hoy = np.where(ag > 0, pers*red/np.maximum(ag, 1), 0.); serv = pers.copy() if escenario == 'proyectada' else hoy; P = pers.sum(); zn = zona(np.median(z))
    D = diseno(P, zn, anios, crecimiento(cod) if crec is None else crec, dotacion, amortiguar)
    # tanque: ladera mas cercana con altura suficiente; si no hay, el punto mas alto con torre
    gx, gy = np.meshgrid(np.arange(box[0]-R, box[2]+R, 30), np.arange(box[1]-R, box[3]+R, 30))
    pt = shapely.points(gx.ravel(), gy.ravel()); un = shapely.union_all(np.array(u, dtype=object)); dd = shapely.distance(pt, un)
    ok = (dd < R) & (dd > 5); zz = dem(gx.ravel()[ok], gy.ravel()[ok]); i = int(np.argmax(zz))
    meta = z.max() + D['p_min'] + 3.; apt = np.where((zz >= meta) & (zz <= meta + 15))[0]   # si alcanza por gravedad, el sitio apto mas cercano
    if len(apt): i = int(apt[np.argmin(dd[ok][apt])])
    txy = (gx.ravel()[ok][i], gy.ravel()[ok][i]); zt = float(zz[i])
    dt = np.linalg.norm(xy - txy, axis=1); alto = z >= zt - P_EST_MAX + 10.          # la aduccion llega a la zona alta, no a una hondonada
    raiz = int(np.argmin(np.where(alto, dt, dt + 1e6)))
    servidos = [b for b in range(len(u)) if serv[b] > 0]
    return dict(G=G, xy=xy, z=z, serv=serv, P=P, zona=zn, D=D, txy=txy, zt=zt, raiz=raiz, cod=cod, gdf=gdf, escenario=escenario, hoy=hoy,
                por_mz=aristas_por_manzano(G, servidos))

def perdida(q, d):
    """Perdida unitaria (m/m) con Darcy-Weisbach. q en m3/s, d en m; friccion de Swamee-Jain, agua a 20 C."""
    q = abs(q); Re = 4*q/(np.pi*d*1.004e-6)
    if Re < 1: return 0.
    f = 64/Re if Re < 2000 else .25/np.log10(RUGOSIDAD/1000/d/3.7 + 5.74/Re**.9)**2
    return f*8*q*q/(9.81*np.pi**2*d**5)

def zonas_presion(T, z, raiz, H, p_min, flujo, extra, alto=frozenset()):
    """Divide la red donde la presion estatica supera P_EST_MAX. Cada zona baja entra por una valvula reductora.

    alto: nodos que deben recibir el agua de la zona de arriba, sin valvula. Devuelve zona por nodo, carga de cada zona, tramos con valvula {(a, b): zona} y tramos cerrados."""
    de, carga, val, cerr = dict.fromkeys(T, 0), {0: H}, {}, []
    def bajar(S, k, entrada):
        bajos = {n for n in S if carga[k] - z[n] > P_EST_MAX}
        if not bajos: return
        arriba = set(nx.node_connected_component(T.subgraph(S - bajos), entrada)); listas = []; falta = [S - arriba]
        while falta:
            for C in sorted((set(c) for c in nx.connected_components(T.subgraph(falta.pop()))), key=min):
                Hc = min(max(z[n] for n in C) + p_min + HOLGURA + extra.get(min(C), 0.), carga[k] - 3.)
                if not C & alto and any(Hc - z[b] <= P_EST_MAX and a in arriba for b in C for a in T[b]): listas.append((C, Hc)); continue
                # la entrada esta en una hondonada y detras hay un cerro: una conduccion a alta presion la cruza hasta el punto mas alto
                cam = nx.multi_source_dijkstra(T.subgraph(C | arriba), arriba, max(C & alto or C, key=lambda n: (z[n], n)))[1]
                arriba |= set(cam); falta.append(C - arriba)
        for C, Hc in listas:
            cr = [(a, b) for b in C for a in T[b] if a in arriba]; ent = [e for e in cr if Hc - z[e[1]] <= P_EST_MAX]
            j = max(carga) + 1; carga[j] = Hc; de.update(dict.fromkeys(C, j))
            e = max(ent, key=lambda e: (flujo.get(frozenset(e), 0.), e)); val[e] = j; cerr.extend(x for x in cr if x != e)
            bajar(C, j, e[1])
    if H - z[raiz] <= P_EST_MAX: bajar(set(T), 0, raiz)
    return de, carga, val, cerr

def _calcular(X, T, q, H, D, zon):
    """Arma el modelo de EPANET y elige diametros. H: nivel minimo del tanque."""
    G, xy, txy, raiz = X['G'], X['xy'], X['txy'], X['raiz']; de, carga, val, cerr = zon
    wn = wntr.network.WaterNetworkModel(); o = wn.options.hydraulic; o.inpfile_units = 'LPS'; o.headloss = 'D-W'; wn.options.time.duration = 0
    z = {n: G.nodes[n]['z'] for n in T}; dm = D['d_min']; geo, V = {}, []
    for n in T: wn.add_junction(f'N{n}', base_demand=q[n], elevation=z[n], coordinates=tuple(G.nodes[n]['xy']))
    wn.add_reservoir('TANQUE', base_head=H, coordinates=txy)
    wn.add_pipe('ADUC', 'TANQUE', f'N{raiz}', length=max(np.hypot(*(np.array(txy) - xy[raiz])), 5.), diameter=dm/1000, roughness=RUGOSIDAD/1000)
    def tubo(nm, a, b, g, L, estado='OPEN'):
        wn.add_pipe(nm, a, b, length=max(L, 1.), diameter=dm/1000, roughness=RUGOSIDAD/1000, initial_status=estado)
        wn.get_link(nm).vertices = [tuple(p) for p in list(g.coords)[1:-1]]; geo[nm] = g
    cer = {frozenset(e) for e in cerr}; vd = {frozenset(e): (e, j) for e, j in val.items()}; arista = {}
    for k, (a, b) in enumerate(T.edges):
        g = G.edges[a, b]['geom']; L = G.edges[a, b]['L']; f = frozenset((a, b)); nm = f'P{k}'
        if f in vd: (a, b), j = vd[f]
        if np.hypot(g.coords[0][0]-G.nodes[a]['xy'][0], g.coords[0][1]-G.nodes[a]['xy'][1]) > .5: g = g.reverse()
        arista[nm] = f
        if f not in vd:
            tubo(nm, f'N{a}', f'N{b}', g, L, 'CLOSED' if f in cer else 'OPEN')
            if f in cer: V.append((f'C{k}', 'cerrada', np.nan, g.interpolate(.5, normalized=True)))
            continue
        # la valvula va donde el terreno llega al limite de la zona de arriba
        zv = min(max(carga[de[a]] - P_EST_MAX, z[b]), carga[j] - 5.); t = float(np.clip((z[a] - zv)/(z[a] - z[b]) if z[a] > z[b] else .5, .1, .9))
        zv = z[a] + t*(z[b] - z[a]); pt = g.interpolate(t, normalized=True)
        for m in 'AB': wn.add_junction(f'V{k}{m}', base_demand=0., elevation=zv, coordinates=(pt.x, pt.y))
        tubo(nm + 'a', f'N{a}', f'V{k}A', substring(g, 0, t, normalized=True), L*t); tubo(nm + 'b', f'V{k}B', f'N{b}', substring(g, t, 1, normalized=True), L*(1-t))
        wn.add_valve(f'VRP{k}', f'V{k}A', f'V{k}B', diameter=dm/1000, valve_type='PRV', initial_setting=carga[j] - zv)
        arista[nm + 'a'] = arista[nm + 'b'] = f; V.append((f'VRP{k}', 'reductora de presion', carga[j] - zv, pt))
    with tempfile.TemporaryDirectory() as tmp:
        for it in range(60):
            r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=os.path.join(tmp, 't')); f = r.link['flowrate'].iloc[0].abs(); camb = 0
            for nme, p in wn.pipes():
                d = p.diameter; i = DIAM.index(round(d*1000))
                if i < len(DIAM) - 1 and (f[nme]/(np.pi*d**2/4) > V_MAX or perdida(f[nme], d) > J_MAX): p.diameter = DIAM[i + 1]/1000; camb += 1
            for v, p in wn.valves(): p.diameter = wn.get_link('P' + v[3:] + 'a').diameter
            if not camb: break
    pr = r.node['pressure'].iloc[0]; return wn, r, f, pr[[f'N{n}' for n in T]], geo, V, arista, it

def hidraulica(X, T, salida=None, gpkg=True):
    """Reparte la demanda, elige diametros, divide en zonas de presion y calcula. Devuelve resumen y capas."""
    G, serv, P, zn, D, txy, zt, raiz, cod, gdf, por_mz = (X[k] for k in 'G serv P zona D txy zt raiz cod gdf por_mz'.split())
    u = gdf.geometry.values; servidos = list(por_mz); fut = serv*D['Pf']/max(P, 1)
    qp = caudales(1., D)[2]/1000; q = dict.fromkeys(T, 0.); sin = 0.
    for b in servidos:
        es = [e for e in por_mz[b] if T.has_edge(*e)]; L = sum(G.edges[e]['lados'][b] for e in es)
        if not es:            # manzano sin calle propia: se conecta al nodo mas cercano a menos de 100 m
            n, d = min(((n, u[b].distance(shapely.Point(X['xy'][n]))) for n in T), key=lambda t: t[1])
            if d < 100: q[n] += fut[b]*qp
            else: sin += fut[b]
            continue
        for e in es:
            for n in e: q[n] += fut[b]*qp * G.edges[e]['lados'][b]/L/2
    Qt = sum(q.values()); qmd = Qt*1000/D['k1']/D['k2']; vol, agua = tanque(qmd*D['k1']); z = {n: G.nodes[n]['z'] for n in T}
    # H es el nivel minimo del tanque; la presion estatica se mide con el maximo, H + agua
    H = zt; una = (dict.fromkeys(T, 0), {0: H + agua}, {}, []); pmin = D['p_min']
    for _ in range(3):
        c = _calcular(X, T, q, H, D, una); falta = pmin - c[3].min()
        if falta <= .01: break
        H += falta + .01
    flujo = {c[6][k]: v for k, v in c[2].items() if k in c[6]}; extra = {}; alto = set(); H0 = H
    for _ in range(12):                                             # si falta presion en una zona, se sube su carga
        zon = zonas_presion(T, z, raiz, H + agua, pmin, flujo, extra, alto); de, carga, val, cerr = zon
        if not val: break
        c = _calcular(X, T, q, H, D, zon); defi = pmin - c[3]
        if defi.max() <= .01: break
        for j in carga:
            C = [n for n in T if de[n] == j]; d = max((defi[f'N{n}'] for n in C), default=0.)
            if d > .01 and j == 0: H += d + .01
            elif d > .01 and min(C) not in extra: extra[min(C)] = d + .5
            elif d > .01: alto |= {n for n in C if defi[f'N{n}'] > .01}      # subir la carga no basto
    else: H = H0; zon = (una[0], {0: H + agua}, {}, [])             # las zonas dejan sectores sin presion: se queda sin dividir y se avisa
    if not zon[2]: c = _calcular(X, T, q, H, D, zon)
    wn, r, f, pr, geo, V, _, it = c; de, carga, val, cerr = zon; Hmax = H + agua
    Dm = pd.Series({n: p.diameter for n, p in wn.pipes()}); L = pd.Series({n: p.length for n, p in wn.pipes()}); vel = f[Dm.index]/(np.pi*Dm**2/4)
    est = pd.Series({f'N{n}': carga[de[n]] - z[n] for n in T}) if val else pd.Series({f'N{n}': Hmax - z[n] for n in T})
    M = T.number_of_edges() - T.number_of_nodes() + 1; uso = L.drop('ADUC')
    S = dict(escenario=X['escenario'], codigo=cod, nombre=gdf.nombre.iloc[0], departamento=gdf.departamento.iloc[0], zona=zn, altitud_m=round(float(np.median(X['z']))),
             personas=int(P), personas_servidas=round(X['hoy'].sum()), cobertura_diseno_pct=round(100*serv.sum()/max(P, 1), 1), periodo_anios=D['anios'], crecimiento_pct=round(D['crec'], 2), crecimiento_equivalente_pct=round(D['crec_eq'], 2), personas_diseno=D['Pf'],
             personas_servidas_diseno=round(fut.sum()), dotacion_l_hab_d=round(D['dot0'], 1), dotacion_diseno_l_hab_d=round(D['dot'], 2), k1=D['k1'], k2=D['k2'],
             caudal_medio_l_s=round(qmd, 2), caudal_max_diario_l_s=round(qmd*D['k1'], 2), caudal_max_horario_l_s=round(Qt*1000, 2), volumen_tanque_m3=vol,
             manzanos=len(u), manzanos_servidos=len(servidos), calles_km=round(sum(d['L'] for *_, d in G.edges(data=True) if not d.get('enlace'))/1000, 2),
             tuberia_km=round(uso.sum()/1000, 2), nodos=T.number_of_nodes(), tramos=T.number_of_edges(), mallas=M,
             presion_min_exigida_m=pmin, presion_min_m=round(float(pr.min()), 1), presion_max_m=round(float(pr.max()), 1), estatica_max_m=round(float(est.max()), 1),
             zonas_presion=len(carga), valvulas_reductoras=len(val), tramos_cerrados=len(cerr), torre_tanque_m=round(float(H - zt), 1), vel_max_m_s=round(float(vel.max()), 2),
             pct_long_vel_menor_0_3=round(100*uso[vel[uso.index] < .3].sum()/uso.sum()), diam_min_mm=round(Dm.min()*1000), diam_max_mm=round(Dm.max()*1000),
             cumple_presion_min=bool(pr.min() >= pmin - .05), requiere_zonas_presion=bool(est.max() > P_EST_MAX + .05), nodos_sobre_70=int((est > P_EST_MAX + .05).sum()), considerar_incendio=bool(D['Pf'] >= INCENDIO),
             personas_sin_tramo=round(sin, 1), balance_error_l_s=round(abs(f['ADUC'] - Qt)*1000, 4), iteraciones=it)
    ids = [f'N{n}' for n in T]
    nod = gpd.GeoDataFrame({'id': ids, 'elev_m': [z[n] for n in T], 'demanda_l_s': [q[n]*1000 for n in T], 'presion_m': pr[ids].values,
          'estatica_m': est[ids].values, 'zona': [de[n] + 1 for n in T]}, geometry=[shapely.Point(G.nodes[n]['xy']) for n in T], crs=gdf.crs)
    tub = gpd.GeoDataFrame({'id': list(geo)}, geometry=list(geo.values()), crs=gdf.crs)
    tub['diam_mm'] = (tub.id.map(Dm)*1000).round(); tub['long_m'] = tub.id.map(L); tub['caudal_l_s'] = tub.id.map(f)*1000; tub['vel_m_s'] = tub.id.map(vel)
    tub['perdida_m_km'] = [perdida(a, b)*1000 for a, b in zip(tub.id.map(f), tub.id.map(Dm))]
    tip = {f'P{k}': 'enlace entre sectores' if G.edges[e].get('enlace') else 'calle' for k, e in enumerate(T.edges)}; tub['tipo'] = [tip[i.rstrip('ab')] for i in tub.id]
    enl = tub[tub.tipo != 'calle']; S.update(enlaces=int(enl.id.str.rstrip('ab').nunique()), enlaces_km=round(float(enl.long_m.sum())/1000, 2))
    ce = {'P' + v[0][1:] for v in V if v[1] == 'cerrada'}; tub['estado'] = ['cerrada' if i in ce else 'abierta' for i in tub.id]
    cal = gpd.GeoDataFrame({'tipo': ['enlace entre sectores' if d.get('enlace') else 'calle' for *_, d in G.edges(data=True)]}, geometry=[d['geom'] for *_, d in G.edges(data=True)], crs=gdf.crs)
    tq = gpd.GeoDataFrame({'id': ['TANQUE'], 'terreno_m': [zt], 'nivel_min_m': [H], 'nivel_max_m': [Hmax], 'volumen_m3': [vol]}, geometry=[shapely.Point(txy)], crs=gdf.crs)
    va = gpd.GeoDataFrame({'id': [v[0] for v in V], 'tipo': [v[1] for v in V], 'ajuste_m': [v[2] for v in V]}, geometry=[v[3] for v in V], crs=gdf.crs)
    mz = gdf.assign(cobertura_pct=np.where(gdf.ag > 0, 100.*gdf.red/gdf.ag.clip(lower=1), np.nan).round(1))
    capas = dict(manzanos=mz, calles=cal, tuberias=tub, nodos=nod, tanque=tq)
    if V: capas['valvulas'] = va
    if salida:
        os.makedirs(salida, exist_ok=True); b = os.path.join(salida, f"{cod}_{X['escenario']}")
        wntr.network.write_inpfile(wn, b + '.inp', units='LPS')
        if gpkg:
            if os.path.exists(b + '.gpkg'): os.remove(b + '.gpkg')
            for nm, x in capas.items(): x.to_file(b + '.gpkg', layer=nm, driver='GPKG')
    return S, capas

# ---- Datos del censo ---------------------------------------------------------
URL = 'https://raw.githubusercontent.com/umayakuy/QGISCenso2024/main/data/poligonos/'
CACHE = os.environ.get('REDESAP_CENSO', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'censo'))

def _archivo(nombre):
    f = os.path.join(CACHE, nombre)
    if not os.path.exists(f):
        os.makedirs(CACHE, exist_ok=True); t = f'{f}.{os.getpid()}'
        urllib.request.urlretrieve(URL + nombre, t); os.replace(t, f)
    return f

def cargar(cod):
    """Manzanos de una poblacion (codigo de 7 caracteres, p. ej. U204101), en UTM."""
    g = gpd.read_parquet(_archivo(cod[:4] + '.geoparquet')); g = g[g.COD.str[:7] == cod]
    if not len(g): raise ValueError(f'No hay manzanos con el codigo {cod}')
    d = pd.read_parquet(_archivo(cod[:4] + '.parquet'), columns=['COD', 'Agua_Total_V', 'Agua_Caneria_de_red_V'])
    g = g.merge(d, on='COD').rename(columns={'Agua_Total_V': 'ag', 'Agua_Caneria_de_red_V': 'red'})
    g['geometry'] = g.geometry.make_valid(); lon = g.total_bounds[0]
    return g.to_crs(32700 + int((lon + 180)//6) + 1).reset_index(drop=True)
