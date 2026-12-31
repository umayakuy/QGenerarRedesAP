"""Arma el ZIP del complemento de QGIS con el modelo entrenado.

python empaquetar.py --modelo salida/modelo.npz
"""
import argparse, glob, os, zipfile

if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--modelo', default='modelos/modelo_v1.npz'); a.add_argument('--salida', default='salida/QGenerarRedesAP.zip'); a = a.parse_args()
    N = 'QGenerarRedesAP/'; F = {N + os.path.basename(f): f for f in glob.glob('complemento/QGenerarRedesAP/*.*')}
    F |= {N + f.replace(os.sep, '/'): f for f in glob.glob('redesap/*.py')}
    F |= {N + 'modelo.npz': a.modelo, N + 'poblaciones_candidatas.csv': 'datos/poblaciones_candidatas.csv'}
    os.makedirs(os.path.dirname(a.salida) or '.', exist_ok=True)
    with zipfile.ZipFile(a.salida, 'w', zipfile.ZIP_DEFLATED) as z:
        for k, f in sorted(F.items()): z.write(f, k)
    print(f'{a.salida}: {len(F)} archivos')
