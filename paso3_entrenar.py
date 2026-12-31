"""Paso 3. Entrena el modelo y lo mide en municipios que nunca vio.

python paso3_entrenar.py --epocas 20
"""
import argparse, os, pickle, numpy as np, torch
from torch import nn
from redesap import modelo

class Red(nn.Module):
    def __init__(s, n, h, capas):
        super().__init__(); s.ent = nn.Linear(n, h); s.fin = nn.Linear(h, 1)
        s.men = nn.ModuleList(nn.Linear(4*h, h) for _ in range(capas)); s.sal = nn.ModuleList(nn.Linear(h, h) for _ in range(capas))
    @staticmethod
    def media(v, i, n):
        return torch.zeros(n, v.shape[1]).index_add(0, i, v)/torch.bincount(i, minlength=n).clamp(min=1)[:, None]
    def forward(s, x, cr, tm, nc, nm):
        h = s.ent(x).relu(); a, b = cr.T; t, m = tm.T
        for men, sal in zip(s.men, s.sal):
            c = s.media(torch.cat([h, h]), torch.cat([a, b]), nc); z = s.media(s.media(h[t], m, nm)[m], t, len(h))
            h = h + sal(men(torch.cat([h, c[a] + c[b], (c[a] - c[b]).abs(), z], 1)).relu())
        return s.fin(h)[:, 0]

def juntar(gs, med, des):
    x, cr, tm, nc, nm = [], [], [], 0, 0; ne = 0
    for g in gs:
        x.append((g['x'] - med)/des); cr.append(g['cruces'] + nc); tm.append(g['tm'] + [ne, nm])
        nc += g['n_cruces']; nm += g['n_mz']; ne += len(g['x'])
    y = np.concatenate([g['y'] for g in gs]); w = np.concatenate([np.full(len(g['y']), PESO if g['corregida'] else 1., np.float32) for g in gs])
    return [torch.tensor(np.concatenate(v)) for v in (x, cr, tm)] + [nc, nm], torch.tensor(y), torch.tensor(w)

def medir(ps, gs):
    """Acierto por longitud de calle y error de longitud total de tuberia."""
    p = np.concatenate(ps) >= .5; y = np.concatenate([g['y'] for g in gs]) > 0; L = np.concatenate([g['largo'] for g in gs])
    tp = L[p & y].sum(); pr, re = tp/L[p].sum(), tp/L[y].sum()
    e = np.median([abs(g['largo'][q >= .5].sum()/g['largo'][g['y'] > 0].sum() - 1) for q, g in zip(ps, gs)])
    return f'precision {pr:.3f}  cobertura {re:.3f}  F1 {2*pr*re/(pr + re):.3f}  error de longitud {100*e:.0f} %'

if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--datos', default='salida/entrenamiento.pkl'); a.add_argument('--salida', default='salida/modelo.npz')
    a.add_argument('--epocas', type=int, default=20); a.add_argument('--oculto', type=int, default=64); a.add_argument('--capas', type=int, default=4)
    a.add_argument('--peso-corregidas', type=float, default=5.); a.add_argument('--semilla', type=int, default=1); a = a.parse_args()
    PESO = a.peso_corregidas; torch.manual_seed(a.semilla); rng = np.random.default_rng(a.semilla)
    D = pickle.load(open(a.datos, 'rb')); mun = sorted({g['cod'][:5] for g in D}); rng.shuffle(mun)
    k = max(1, len(mun)*15//100); val, pru = set(mun[:k]), set(mun[k:2*k])
    V = [g for g in D if g['cod'][:5] in val]; P = [g for g in D if g['cod'][:5] in pru]; E = [g for g in D if g['cod'][:5] not in val | pru]
    X = np.concatenate([g['x'] for g in E]); med, des = X.mean(0), X.std(0) + 1e-6
    print(f'Entrenamiento {len(E)}, validacion {len(V)}, prueba {len(P)} poblaciones')
    red = Red(len(modelo.RASGOS), a.oculto, a.capas); opt = torch.optim.AdamW(red.parameters(), 2e-3, weight_decay=1e-4)
    pla = torch.optim.lr_scheduler.CosineAnnealingLR(opt, a.epocas); bce = nn.BCEWithLogitsLoss(reduction='none'); mejor, est = 1e9, None
    vx, vy, _ = juntar(V, med, des)
    for ep in range(1, a.epocas + 1):
        o = rng.permutation(len(E)); tot = 0; red.train()
        for i in range(0, len(o), 8):
            x, y, w = juntar([E[j] for j in o[i:i+8]], med, des); per = (bce(red(*x), y)*w).sum()/w.sum()
            opt.zero_grad(); per.backward(); opt.step(); tot += per.item()*len(o[i:i+8])
        pla.step(); red.eval()
        with torch.no_grad(): v = bce(red(*vx), vy).mean().item()
        if v < mejor: mejor, est = v, {n: t.clone() for n, t in red.state_dict().items()}
        if ep % 5 == 0 or ep == 1: print(f'epoca {ep:3d}  perdida {tot/len(E):.3f}  validacion {v:.3f}', flush=True)
    W = {n: t.numpy() for n, t in est.items()} | dict(media=med, desv=des, capas=a.capas)
    os.makedirs(os.path.dirname(a.salida) or '.', exist_ok=True); np.savez(a.salida, **W)
    print('\nEn municipios que el modelo no vio:')
    print('  modelo            ', medir([modelo.predecir(W, g) for g in P], P))
    print('  todas las calles junto a manzanos servidos', medir([(g['x'][:, 2] > 0).astype(float) for g in P], P))
    print('Para el paso 4, pruebe con poblaciones que no vio:', ' '.join(g['cod'] for g in P[:4]))
    print('Guardado en', a.salida)
