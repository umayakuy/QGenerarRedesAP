# QGenerarRedesAP

IA para crear redes de agua potable sintéticas a partir de los manzanos del Censo 2024 de Bolivia. Tiene dos partes: un complemento de QGIS que crea las redes y cuatro pasos para entrenar el modelo que usa.

Las redes son verosímiles, **no son las redes reales** de cada población.

## Complemento de QGIS

Requiere QGIS 3.44 o posterior e internet.

1. Arme el ZIP con `python empaquetar.py` (queda en `salida/QGenerarRedesAP.zip`).
2. En QGIS: **Complementos > Administrar e instalar complementos > Instalar a partir de ZIP**.
3. Abra **Complementos > QGenerarRedesAP > Generar red de agua potable**. Si faltan paquetes de Python, un botón los instala en una carpeta propia.
4. Elija la población y pulse **Generar red**. Se guardan un `.gpkg` para QGIS y un `.inp` para EPANET.

Los manzanos se pintan según su cobertura (viviendas con cañería de red sobre viviendas con dato de agua): azul sólido al 100 %, blanco al 0 % y rayado gris sin dato.

El ZIP lleva `modelos/modelo_v1.npz`. Para usar un modelo que usted entrenó: `python empaquetar.py --modelo salida/modelo.npz`.

## Entrenar el modelo paso a paso

**Sin instalar nada:** abra [el cuaderno en Google Colab](https://colab.research.google.com/github/umayakuy/QGenerarRedesAP/blob/main/entrenar_en_colab.ipynb) y ejecute las celdas en orden.

**En su computadora** (Python 3.10 o posterior):

```
pip install -r requirements.txt
```

| Paso | Comando | Qué hace | Qué revisar |
|---|---|---|---|
| 1 | `python paso1_generar.py U204101 U707304` | Crea redes con reglas | Los `.gpkg` en QGIS y los `.inp` en EPANET |
| 2 | `python paso2_datos.py --n 300` | Arma el conjunto de entrenamiento | Cuántas poblaciones y tramos hay, y cuántas se omitieron |
| 3 | `python paso3_entrenar.py` | Entrena el modelo y lo mide en municipios que no vio | F1 y error de longitud frente a la referencia simple |
| 4 | `python paso4_crear.py U204101 --densidad 0.5` | Crea una red con el modelo | La red en QGIS, comparada con la del paso 1 |

Los códigos de población están en `datos/poblaciones_candidatas.csv`. Los resultados quedan en `salida/`. Los datos del censo se descargan solos de [QGISCenso2024](https://github.com/umayakuy/QGISCenso2024) y la elevación, de Copernicus (30 m).

`--densidad` va de 0,3 (red ramificada) a 0,9 (tubería en casi todas las calles).

En la primera corrida (300 poblaciones, 41 de prueba en municipios no vistos) el modelo obtuvo F1 = 0,949, frente a 0,905 de poner tubería en todas las calles junto a manzanos servidos. Eso mide cuánto imita a las reglas, no cuánto se parece a redes reales.

## Enseñarle al modelo con sus correcciones

En los pasos 1 a 3 el modelo solo aprende a imitar las reglas. Mejora de verdad cuando aprende de redes revisadas por un ingeniero:

1. Abra en QGIS el `.gpkg` de una población (del complemento o de los pasos 1 o 4) y edite la capa `tuberias`: borre los tramos que no pondría y dibuje los que faltan, siguiendo la capa `calles`.
2. Guarde el archivo, con el mismo nombre, en la carpeta `corregidas/`.
3. Ejecute `python paso2_datos.py --n 300 --corregidas corregidas` y luego el paso 3. Cada red corregida pesa cinco veces más (`--peso-corregidas`).

## Cómo funciona

- **Calles:** se deducen de los huecos entre manzanos. La calle perimetral es supuesta.
- **Trazado:** el modelo es una red neuronal de grafos que da a cada tramo de calle la probabilidad de llevar tubería. Un algoritmo asegura después que la red quede conectada.
- **Hidráulica:** no la decide la IA. La demanda, los diámetros y las presiones se calculan con reglas y EPANET.

## Supuestos por validar

Están al inicio de `redesap/generador.py`:

- Dotación, k1 y k2 vienen de la NB 689 (tablas 2.2 y 2.3).
- Son criterio propio, sin contrastar con el capítulo 9 de la NB 689: presión entre 10 y 70 m.c.a., velocidad máxima de 1,5 m/s, pérdida máxima de 10 m/km y diámetro mínimo de 38 mm.
- El tanque se ubica en un sitio alto a menos de 300 m. La fuente no se modela.
- No hay zonas de presión: `requiere_zonas_presion` avisa cuándo harían falta.

## Autor

Desarrollado por: Ing. MSc. Jorge Ayala Niño de Guzmán
