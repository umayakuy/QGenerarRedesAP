"""Generador por reglas de redes de agua potable sinteticas a partir de manzanos censales.

preparar()    manzanos -> calles, elevacion, poblacion servida y tanque supuesto
trazar()      reglas: por que calles pasa la tuberia
hidraulica()  demanda, diametros y presiones con EPANET
"""
import os, tempfile, urllib.request
import numpy as np, pandas as pd, geopandas as gpd, shapely, networkx as nx, pyproj, wntr
from scipy.spatial import Voronoi, cKDTree

# ---- Supuestos (editar aqui) ------------------------------------------------
# Dotacion media diaria, l/hab-d: punto medio de los rangos de la Tabla 2.2 de NB 689
TOPES = [500, 2000, 5000, 20000, 100000, np.inf]
DOTACION = {'altiplano': [40, 50, 65, 90, 125, 175], 'valles': [60, 70, 85, 120, 175, 225],
            'llanos': [80, 90, 105, 150, 225, 300]}
K1 = 1.5                      # NB 689: 1,20 a 1,50; se usa el mayor
P_MIN = 10.                   # m.c.a., criterio propio (capitulo de redes de la norma no leido)
P_EST_MAX = 70.               # m.c.a., criterio propio
V_MAX = 1.5                   # m/s, criterio propio
J_MAX = 0.010                 # perdida unitaria maxima m/m, criterio propio
DIAM = [38, 50, 75, 100, 150, 200, 250, 300, 400]   # mm, serie comercial simplificada
C_HW = 140                    # PVC
FRENTE = 0.5                  # fraccion del perimetro con calle que debe tener tuberia (densidad de la red)
RADIO_TANQUE = 300.           # m alrededor de la poblacion donde se busca el punto mas alto
PESO_BORDE = 1.5              # penaliza la calle perimetral supuesta

def k2(p):                    # NB 689, Tabla 2.3, interpolada
    return float(np.interp(p, [0, 2000, 10000, 100000], [2.2, 2.0, 1.8, 1.5]))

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

def grafo_calles(u, fusion=9., espuela=25.):
    """Grafo con nodos en cruces; cada arista guarda su linea y los manzanos a cada lado."""
    V, rv, lados = segmentos_calle(u)
    g = nx.Graph()
    for (a, b), s in zip(rv, lados):
        if a != b: g.add_edge(int(a), int(b), lados=set(map(int, s)))
    for a, b, d in g.edges(data=True): d['L'] = float(np.linalg.norm(V[a] - V[b]))
    g = g.subgraph(max(nx.connected_components(g), key=lambda c: g.subgraph(c).size('L'))).copy()
    def cadenas(g):
        fin = {n for n in g if g.degree(n) != 2} or {next(iter(g))}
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

def preparar(gdf, cod):
    """gdf: manzanos en UTM con personas, ag (viviendas con dato), red (con caneria)."""
    u = gdf.geometry.values; G = grafo_calles(np.array(u, dtype=object))
    xy = np.array([G.nodes[n]['xy'] for n in G]); box = shapely.total_bounds(np.array(u, dtype=object))
    R = RADIO_TANQUE; dem = DEM(gdf.crs, (box[0]-R, box[1]-R, box[2]+R, box[3]+R))
    z = dem(xy[:, 0], xy[:, 1])
    for n in G: G.nodes[n]['z'] = float(z[n])
    # poblacion servida y demanda
    pers = gdf.personas.values.astype(float); red = gdf.red.values; ag = gdf.ag.values
    serv = np.where(ag > 0, pers*red/np.maximum(ag, 1), 0.); P = pers.sum(); zn = zona(np.median(z))
    dot = DOTACION[zn][int(np.searchsorted(TOPES, P))]; kk = K1*k2(P)
    # tanque: ladera mas cercana con altura suficiente; si no hay, el punto mas alto con torre
    gx, gy = np.meshgrid(np.arange(box[0]-R, box[2]+R, 30), np.arange(box[1]-R, box[3]+R, 30))
    pt = shapely.points(gx.ravel(), gy.ravel()); un = shapely.union_all(np.array(u, dtype=object)); dd = shapely.distance(pt, un)
    ok = (dd < R) & (dd > 5); zz = dem(gx.ravel()[ok], gy.ravel()[ok]); i = int(np.argmax(zz))
    meta = z.max() + P_MIN + 2.; apt = np.where((zz >= meta) & (zz <= meta + 15))[0]   # si alcanza por gravedad, el sitio apto mas cercano
    if len(apt): i = int(apt[np.argmin(dd[ok][apt])])
    txy = (gx.ravel()[ok][i], gy.ravel()[ok][i]); zt = float(zz[i])
    raiz = int(np.argmin(np.linalg.norm(xy - txy, axis=1)))
    servidos = [b for b in range(len(u)) if serv[b] > 0]
    return dict(G=G, xy=xy, z=z, serv=serv, P=P, zona=zn, dot=dot, kk=kk, txy=txy, zt=zt, raiz=raiz, cod=cod, gdf=gdf,
                por_mz=aristas_por_manzano(G, servidos))

def hidraulica(X, T, salida=None, gpkg=True):
    """Reparte la demanda, elige diametros y calcula presiones. Devuelve resumen y capas."""
    G, xy, serv, P, zn, dot, kk, txy, zt, raiz, cod, gdf, por_mz = (X[k] for k in
        'G xy serv P zona dot kk txy zt raiz cod gdf por_mz'.split())
    u = gdf.geometry.values; servidos = list(por_mz)
    q = dict.fromkeys(T, 0.); sin = 0.
    for b in servidos:
        es = [e for e in por_mz[b] if T.has_edge(*e)]; L = sum(G.edges[e]['lados'][b] for e in es)
        if not es:            # manzano sin calle propia: se conecta al nodo mas cercano a menos de 100 m
            n, d = min(((n, u[b].distance(shapely.Point(xy[n]))) for n in T), key=lambda t: t[1])
            if d < 100: q[n] += serv[b]*dot*kk/86400/1000
            else: sin += serv[b]
            continue
        for e in es:
            for n in e: q[n] += serv[b]*dot*kk/86400/1000 * G.edges[e]['lados'][b]/L/2
    # modelo EPANET
    wn = wntr.network.WaterNetworkModel(); wn.options.hydraulic.inpfile_units = 'LPS'; wn.options.hydraulic.headloss = 'H-W'
    wn.options.time.duration = 0
    for n in T: wn.add_junction(f'N{n}', base_demand=q[n], elevation=G.nodes[n]['z'], coordinates=tuple(G.nodes[n]['xy']))
    wn.add_reservoir('TANQUE', base_head=zt + 2, coordinates=txy)
    La = max(np.hypot(*(np.array(txy) - xy[raiz])), 5.)
    wn.add_pipe('ADUC', 'TANQUE', f'N{raiz}', length=La, diameter=DIAM[1]/1000, roughness=C_HW)
    for k, (a, b) in enumerate(T.edges):
        g = G.edges[a, b]['geom']; c = list(g.coords)
        if np.hypot(c[0][0]-G.nodes[a]['xy'][0], c[0][1]-G.nodes[a]['xy'][1]) > .5: c = c[::-1]
        wn.add_pipe(f'P{k}', f'N{a}', f'N{b}', length=max(G.edges[a, b]['L'], 1.), diameter=DIAM[0]/1000, roughness=C_HW)
        wn.get_link(f'P{k}').vertices = [tuple(p) for p in c[1:-1]]
    tmp = tempfile.TemporaryDirectory(); pref = os.path.join(tmp.name, 't')
    H = zt + 2.
    for it in range(60):
        r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=pref); f = r.link['flowrate'].iloc[0].abs(); camb = 0
        for nme, p in wn.pipes():
            Dm = p.diameter; v = f[nme]/(np.pi*Dm**2/4); J = 10.67*(f[nme]/C_HW)**1.852/Dm**4.87
            if (v > V_MAX or J > J_MAX) and round(Dm*1000) < DIAM[-1]:
                p.diameter = DIAM[DIAM.index(round(Dm*1000)) + 1]/1000; camb += 1
        if not camb: break
    pr = r.node['pressure'].iloc[0].drop('TANQUE')
    H = max(H, H + P_MIN - pr.min()); wn.get_node('TANQUE').base_head = H
    r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=pref)
    pr = r.node['pressure'].iloc[0].drop('TANQUE'); f = r.link['flowrate'].iloc[0].abs()
    D = pd.Series({n: p.diameter for n, p in wn.pipes()}); L = pd.Series({n: p.length for n, p in wn.pipes()}); vel = f/(np.pi*D**2/4)
    est = pd.Series({f'N{n}': H - G.nodes[n]['z'] for n in T}); Qt = sum(q.values())
    M = T.number_of_edges() - T.number_of_nodes() + 1
    S = dict(codigo=cod, nombre=gdf.nombre.iloc[0], departamento=gdf.departamento.iloc[0], zona=zn, altitud_m=round(float(np.median(X['z']))),
             personas=int(P), personas_servidas=round(serv.sum()), dotacion_l_hab_d=dot, caudal_max_horario_l_s=round(Qt*1000, 2),
             manzanos=len(u), manzanos_servidos=len(servidos), calles_km=round(sum(d['L'] for *_, d in G.edges(data=True))/1000, 2),
             tuberia_km=round((L.sum()-La)/1000, 2), nodos=T.number_of_nodes(), tramos=T.number_of_edges(), mallas=M,
             presion_min_m=round(float(pr.min()), 1), presion_max_m=round(float(pr.max()), 1), estatica_max_m=round(est.max(), 1),
             torre_tanque_m=round(H - zt, 1), vel_max_m_s=round(vel.max(), 2), pct_long_vel_menor_0_3=round(100*L[vel < .3].sum()/L.sum()),
             diam_max_mm=round(D.max()*1000), requiere_zonas_presion=bool(est.max() > P_EST_MAX), personas_sin_tramo=round(sin, 1),
             balance_error_l_s=round(abs(f['ADUC'] - Qt)*1000, 4), iteraciones=it)
    nod = gpd.GeoDataFrame({'id': [f'N{n}' for n in T], 'elev_m': [G.nodes[n]['z'] for n in T], 'demanda_l_s': [q[n]*1000 for n in T],
          'presion_m': [pr[f'N{n}'] for n in T]}, geometry=[shapely.Point(G.nodes[n]['xy']) for n in T], crs=gdf.crs)
    tub = gpd.GeoDataFrame({'id': [f'P{k}' for k in range(M + T.number_of_nodes() - 1)]}, geometry=[G.edges[e]['geom'] for e in T.edges], crs=gdf.crs)
    tub['diam_mm'] = (tub.id.map(D)*1000).round(); tub['long_m'] = tub.id.map(L); tub['caudal_l_s'] = tub.id.map(f)*1000; tub['vel_m_s'] = tub.id.map(vel)
    cal = gpd.GeoDataFrame(geometry=[d['geom'] for *_, d in G.edges(data=True)], crs=gdf.crs)
    tq = gpd.GeoDataFrame({'id': ['TANQUE'], 'terreno_m': [zt], 'nivel_agua_m': [H]}, geometry=[shapely.Point(txy)], crs=gdf.crs)
    mz = gdf.assign(cobertura_pct=np.where(gdf.ag > 0, 100.*gdf.red/gdf.ag.clip(lower=1), np.nan).round(1))
    capas = dict(manzanos=mz, calles=cal, tuberias=tub, nodos=nod, tanque=tq)
    if salida:
        os.makedirs(salida, exist_ok=True); b = os.path.join(salida, cod)
        wntr.network.write_inpfile(wn, b + '.inp', units='LPS')
        for nm, x in capas.items():
            if gpkg: x.to_file(b + '.gpkg', layer=nm, driver='GPKG')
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
