# 9. Cuidar la tarjeta: revisar, probar y reparar

**Español** · [English](../en/09_card_care.md)

## Problema

Una cámara que de pronto dice «No se puede escribir en esta tarjeta», o que corta la grabación
al minuto, puede tener detrás causas muy distintas, y cada una pide otra cosa:

| Causa | Qué se ve | Qué sirve |
|---|---|---|
| Sistema de archivos a medio escribir (se cortó la corriente o se sacó la tarjeta) | FAT marcada como «sucia», copias de la FAT distintas | corregirlo (chkdsk) |
| Bloqueo de solo lectura de Windows | Windows no deja escribir ni borrar | quitar el atributo |
| Tarjeta gastada: la memoria flash ya no retiene en algunas zonas | errores al leer o al escribir a partir de cierto punto | cambiarla |
| Tarjeta que se bloqueó por dentro al final de su vida | sigue en solo lectura aunque se quite el atributo | cambiarla |
| Tarjeta falsa: dice medir más de lo que guarda | lo escrito pasado su tamaño real se pierde o pisa el principio | usarla solo con su tamaño real |
| Tarjeta lenta para video | la cámara corta la grabación aunque la tarjeta esté sana | una más rápida |

Antes de esta sección, la aplicación solo rescataba el contenido. La sección «Revisar tarjeta»
(`recuperador/core/salud_tarjeta.py`) distingue estas causas y, cuando tiene arreglo, lo aplica.

## Lo que no se negocia

Es la única parte que escribe en una tarjeta. Cuatro candados, todos en el motor y no en la
interfaz:

1. **Solo discos extraíbles** (`comprobar_apta`): nunca el disco de Windows ni uno interno.
   El trabajo vuelve a preguntar a Windows por el disco con su número y su tamaño
   (`trabajos.trabajo_tarjeta`): lo que mande la interfaz no basta.
2. **Copia completa de la tarjeta tal como está ahora** (`exigir_copia`): tiene que existir la
   copia `.img` de «Rescatar fotos», del mismo tamaño y con su mapa terminado; su **índice
   entero** tiene que ser idéntico al de la tarjeta (`regiones_indice`: primer y último MiB, y de
   cada volumen el arranque, las FAT y la carpeta raíz; en exFAT, también el mapa de clústeres
   ocupados), y 128 sectores repartidos por toda la copia (al menos uno con contenido) tienen que
   coincidir (`copia_completa`). Comparar el índice entero es lo que pilla una **copia vieja**: si
   después de copiarla se tomaron fotos nuevas, la FAT ya no es la misma aunque los datos nuevos
   caigan lejos de cualquier muestra. Antes solo se comparaban 32 sectores sueltos (en una tarjeta
   de 32 GB, uno cada ~1 GB), y una copia del lunes dejaba formatear la tarjeta con las fotos del
   martes; lo encontró la auditoría de seguridad y lo cubre
   `test_copia_vieja_no_vale_si_la_tarjeta_tiene_fotos_nuevas`.
   Después de una operación propia, la tarjeta ya no coincide con la copia; para poder seguir
   (probar y luego formatear) se guarda junto a la copia un sello con la huella de ese mismo
   índice tal como quedó (`sellar`). Si después se graba, borra o mueve cualquier archivo, el
   índice cambia y el sello ya no vale (antes la huella era solo del primer y del último MiB, que
   tras formatear con alineación de 4 MiB casi nunca cambian).
3. **Lo que no se pudo copiar, aparte.** Si la copia tiene zonas que no se pudieron leer,
   escribir en la tarjeta quita la última oportunidad de leerlas con otro lector. Hace falta un sí
   explícito que diga cuánto falta (`CopiaConHuecos`, «Sí, aunque falten 3.2 MB»).
4. **Confirmación** en la interfaz, que dice qué se va a borrar.

«Revisar» solo lee y no necesita nada de esto.

## Prueba de escritura

Es la misma idea que H2testw y F3: escribir toda la tarjeta y volver a leerla. Cada bloque de
1 MiB lleva una cabecera con una marca y **su propia posición**, y un relleno que depende de ella
(`patron`). Al leer:

- si el bloque vuelve igual, esa zona guarda bien;
- si vuelve el bloque de **otra** posición, la tarjeta es de las falsas que «dan la vuelta»: lo
  escrito pasado su tamaño real cae otra vez al principio. El tamaño real es el máximo común
  divisor de las distancias entre la posición pedida y la que volvió;
- si se aceptó la escritura pero vuelven ceros o basura a partir de un punto, y todo lo
  anterior está bien, es de las falsas que tiran lo que no les cabe;
- si la escritura misma falla ocho veces seguidas, la tarjeta dejó de aceptar datos en ese
  punto (gastada), que es lo que ve la cámara cuando corta la grabación.

Se escribe todo antes de leer nada: si se leyera cada bloque justo después de escribirlo, una
falsa que da la vuelta lo devolvería bien desde su caché y no se notaría.

Cada prueba lleva además una **marca al azar** en la cabecera de sus bloques (`patron(…, sesion)`).
Antes de formatear y de sellar, se leen unos bloques y tienen que llevar esa marca
(`_sigue_siendo_la_probada`): si a mitad de una prueba de horas se puso otra tarjeta en el mismo
lector (Windows le da el mismo número de disco), no se formatea ni se sella nada. Las órdenes de
diskpart van por su entrada estándar, sin guion en `%TEMP%` que otro programa pudiera cambiar.

La velocidad que importa para video es la **sostenida**: la mínima en tramos de 32 MiB, no la
media. Se compara con lo que necesita una cámara (unos 2 MB/s una compacta en VGA o HD, 6 MB/s
Full HD, 30 MB/s 4K), que es lo que miden las clases de velocidad de la norma SD (clase 4 =
4 MB/s, clase 10 = 10 MB/s, U3 = 30 MB/s).

La prueba **rápida** escribe una muestra: los 16 primeros y últimos MiB, cada potencia de dos
y sus vecinos (donde las falsas suelen dar la vuelta) y 256 bloques repartidos. Encuentra las
falsas en segundos, pero no ve una zona gastada pequeña ni mide la velocidad sostenida.

Antes de la prueba se hace `diskpart clean`: sin volúmenes montados, Windows deja escribir en
todos los sectores del disco físico. Al terminar se formatea (si es falsa, solo con su tamaño
real); si casi nada guarda bien, no se formatea y se dice.

## Formato

`guion_formato` genera las órdenes de diskpart: quitar solo lectura, `clean`, una partición
primaria alineada a 4 MiB (las tarjetas borran en bloques de ese orden) y FAT32 hasta 32 GB o
exFAT por encima, como pide la norma SD para SDHC y SDXC. La etiqueta se limpia a 11
caracteres.

## Revisar (solo lee)

`diagnosticar` pregunta a Windows si la ve en solo lectura, mide la lectura de 64 MiB del
centro, y lee el sistema de archivos con el mismo código que la recuperación
(`sistema_archivos.localizar_particiones`, `_parametros`): en FAT32, el bit de «apagado
limpio» de la entrada 1 de la FAT y cuántos sectores difieren entre las dos copias; en exFAT,
la bandera `VolumeDirty`. Si se le da la copia, suma los sectores que su mapa marca como
ilegibles.

## Comprobación

`tests/test_salud_tarjeta.py` (23 pruebas) usa tarjetas simuladas con un reloj de mentira:

| Caso | Lo que se comprueba |
|---|---|
| sana, 20 MB/s | 0 fallos, tamaño completo, 20 MB/s medios y sostenidos, «sana», sirve para Full HD y no para 4K |
| falsa que da la vuelta (256 MiB que guardan 64), completa y rápida | detecta repetidos y el tamaño real exacto, «falsa» |
| falsa que tira lo que no le cabe (128 que guardan 40) | tamaño real exacto, «falsa» |
| deja de aceptar escrituras a los 100 MiB | dónde dejó de escribir y cuántos MiB, «dañada» (no «falsa») |
| un solo bloque malo | «dañada», no «falsa» |
| 1,2 MB/s | «lenta», «demasiado lenta para grabar video» |
| sin copia, copia de otra tarjeta, copia a medias | no se escribe |
| formatear sella y deja seguir; si la tarjeta cambia, el sello no vale | |
| disco de Windows disfrazado de extraíble desde la interfaz | no se toca |
| FAT32 sana, sucia y con copias de la FAT distintas | se distinguen las tres |
| revisar | no llama nunca a escribir |

## Lo que no se midió

La prueba no se ha pasado todavía en una tarjeta falsa de verdad ni se ha comparado con
H2testw o F3 sobre la misma tarjeta. chkdsk y diskpart son de Windows: aquí solo se comprueba
qué órdenes se les mandan.
