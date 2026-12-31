# QGenerarRedesAP

IA para crear redes de agua potable sintéticas a partir de los manzanos del Censo 2024 de Bolivia. Tiene dos partes: un complemento de QGIS que crea las redes y cuatro pasos para entrenar el modelo que usa.

Las redes son verosímiles, **no son las redes reales** de cada población.

## Complemento de QGIS

Requiere QGIS 3.44 o posterior e internet.

1. Arme el ZIP con `python empaquetar.py` (queda en `salida/QGenerarRedesAP.zip`).
2. En QGIS: **Complementos > Administrar e instalar complementos > Instalar a partir de ZIP**.
3. Abra **Complementos > QGenerarRedesAP > Generar red de agua potable**. Si faltan paquetes de Python, un botón los instala en una carpeta propia.
4. Elija la población y pulse uno de los dos botones:
   - **Generar red actual:** población y cobertura de hoy.
   - **Generar red proyectada:** población futura y 100 % de las viviendas. Usa el período de diseño y el crecimiento de la ventana.

Cada red se guarda por separado (`U204101_actual`, `U204101_proyectada`), en un `.gpkg` para QGIS y un `.inp` para EPANET.

Los manzanos se pintan según su cobertura (viviendas con cañería de red sobre viviendas con dato de agua): azul sólido al 100 %, blanco al 0 % y rayado gris sin dato. En la capa `valvulas`, los rombos verdes son válvulas reductoras de presión y los negros, tramos cerrados entre zonas.

El ZIP lleva `modelos/modelo_v4.npz`. Para usar un modelo que usted entrenó: `python empaquetar.py --modelo salida/modelo.npz`.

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

`--escenario actual` o `--escenario proyectada` elige la red en los pasos 1 y 4; por defecto, proyectada. El paso 2 usa cada uno en la mitad de las poblaciones, al azar.

`--densidad` va de 0,3 (red ramificada) a 0,9 (tubería en casi todas las calles).

En la corrida con los criterios de la NB 689 (300 poblaciones, la mitad con cada escenario, 41 de prueba en municipios no vistos) el modelo obtuvo F1 = 0,963, frente a 0,913 de poner tubería en todas las calles junto a manzanos servidos. Eso mide cuánto imita a las reglas, no cuánto se parece a redes reales.

## Enseñarle al modelo con sus correcciones

En los pasos 1 a 3 el modelo solo aprende a imitar las reglas. Mejora de verdad cuando aprende de redes revisadas por un ingeniero:

1. Abra en QGIS el `.gpkg` de una población (del complemento o de los pasos 1 o 4) y edite la capa `tuberias`: borre los tramos que no pondría y dibuje los que faltan, siguiendo la capa `calles`.
2. Guarde el archivo, con el mismo nombre (incluido `_actual` o `_proyectada`), en la carpeta `corregidas/`.
3. Ejecute `python paso2_datos.py --n 300 --corregidas corregidas` y luego el paso 3. Cada red corregida pesa cinco veces más (`--peso-corregidas`).

## Cómo funciona

- **Calles:** se deducen de los huecos entre manzanos. La calle perimetral es supuesta.
- **Trazado:** el modelo es una red neuronal de grafos que da a cada tramo de calle la probabilidad de llevar tubería. Un algoritmo asegura después que la red quede conectada.
- **Hidráulica:** no la decide la IA. La demanda, los diámetros y las presiones se calculan con reglas y EPANET.

## Criterios de cálculo

Están al inicio de `redesap/generador.py`. `python verificar.py` los comprueba con un caso resuelto en una planilla de diseño.

| Criterio | Valor | Origen |
|---|---|---|
| Población futura | Geométrica, 20 años, con el crecimiento del municipio entre 2012 y 2024. Mínimo 1 %; si pasa de 3 %, empieza en esa tasa (máximo 5 %) y baja hasta 3 % al final | NB 689 2.3.1 y censo; la amortiguación es criterio propio |
| Dotación | 75 % del rango de la Tabla 2.2 según la población futura, más 0,5 % anual | NB 689, planilla |
| k1 y k2 | 1,5 y el mayor valor de cada clase (2,2 a 1,5) | NB 689 |
| Presión dinámica mínima | 5, 10 o 13 m.c.a. según la población, con el tanque en su nivel mínimo | NB 689 9.5.5 |
| Presión estática máxima | 70 m.c.a. con el tanque lleno; si se supera, se divide en zonas con válvulas reductoras | NB 689 9.5.5 |
| Velocidad máxima | 2,0 m/s | NB 689 9.5.6 |
| Diámetro mínimo | 25, 40 o 50 mm según la población | NB 689 9.5.7 |
| Pérdida | Darcy-Weisbach, rugosidad 0,007 mm, hasta 10 m/km | Planilla; NB 689 9.5.8 |
| Tanque | El mayor entre 25 % del consumo máximo diario y 4 horas de reserva | Planilla; NB 689 8.5 |

Falta validar o no está incluido:

- La red actual usa la población de hoy también para elegir dotación, k2, presión y diámetro mínimos.
- En la red proyectada, la población crece en los mismos manzanos: no se agregan áreas de expansión.
- El tanque se ubica en un sitio alto a menos de 300 m. La fuente y el bombeo no se modelan.
- Los sectores separados de una población se unen con enlaces rectos de hasta 1 km (`tipo` = `enlace entre sectores`, en fucsia). Su recorrido es supuesto. `personas_sin_tramo` dice cuánta gente queda fuera.
- El caudal contra incendios solo se avisa, desde 10.000 habitantes.
- Muchos tramos quedan por debajo de 0,30 m/s porque llevan poco caudal.
- `nodos_sobre_70` cuenta los nodos con más de 70 m.c.a.: están en conducciones que cruzan una hondonada para llegar a un punto alto.

## Autor

Desarrollado por: Ing. MSc. Jorge Ayala Niño de Guzmán
