# Validación G · noxaluna-feed

La validación en vivo está pendiente. Integrar sobre la rama que conserva los datos. El ZIP aporta código y pruebas. Nunca sustituir el directorio de trabajo eliminando archivos de producción.

## Prueba sin red de los scripts

Desde la raíz del repositorio, con Python 3.11 y 3.12, en entornos separados con requirements.txt instalado y Git disponible en Linux, ejecutar `python -B -m unittest discover -s tests -v`. Los remotos de prueba son locales y temporales.

## Antes de publicar

1. Comprobar que main está al día. Mantener apagadas las automatizaciones anteriores y coordinar las pruebas de los dos repositorios si comparten token. La exclusión mutua es local a cada repositorio.
2. Conservar el SHA previo, una copia segura de los historiales y el estado de los destinos. Revisar que la rama permite guardar con el token de Actions. No reducir la protección de la rama para resolver incidencias.
3. Lanzar manualmente desde main con la opción de simulación marcada. Esta prueba consulta fuentes reales y necesita conectividad. Confirmar errores=0, enviados=0, ausencia de commits y cifras esperadas. Los contenidos de las fuentes pueden cambiar entre la simulación y el envío.
4. Ejecutar Feed Mentor en seco primero. Comparar los dos RSS existentes con sus historiales. En un ensayo controlado de escritura ejecutar solo Feed Mentor y revisar XML, GUID, fechas y cambios de Git antes de iniciar Publicador. Un resultado vacío, malformado o con menos de la mitad de los elementos previos queda bloqueado. Revisar a mano las reducciones legítimas. La ventana del generador sigue siendo de 30 recomendaciones por curador.
5. Verificar publicador/historial.json, nombres únicos, destinos, rotación y estado de la semilla. Si falta el historial en producción se debe recuperar la copia migrada. SEMILLA_SIN_ENVIAR=true consume todas las pendientes y entradas visibles sin publicar. No usar como prueba.
6. La cola persistente guarda campos de entradas RSS, incluidos enlaces y texto. Revisar la visibilidad de Git y usar solo fuentes cuyo contenido pueda conservarse en el repositorio. Si una URL contiene credenciales o enlaces privados, no realizar el ensayo hasta revisar su tratamiento. La cola conserva el orden de llegada, invierte la lista recibida suponiendo las novedades primero y da prioridad a lo que ya esperaba. Las entradas nunca observadas por el bot no pueden recuperarse. El historial deja de recortarse a 600 claves para evitar que las entradas antiguas reaparezcan.
7. En una copia privada con un solo feed de prueba y destino aislado, validar una entrada, después seis. Esperar cinco y una en dos ejecuciones, con una mención por grupo. Revisar también dos feeds y un rechazo inicial. Un canal pendiente bloquea a todos los feeds que usen ese canal. Una fuente inválida conserva su cola sin procesarla.
8. Para producción comprobar la simulación de todos los feeds y el estado de la semilla. Desmarcar simulación una sola vez para un lote autorizado. Verificar los IDs de los mensajes, los logs y la rotación. Volver al modo de prueba para confirmar la deduplicación y las pendientes.

## Incidencias y recuperación

- Antes de cada POST se guarda una reserva por destino en publicador/pendientes_discord.json. En Actions se exige su push antes de transmitir. En ejecución local ordinaria solo se escribe en disco. Las pruebas desde otra carpeta no sustituyen esta garantía. Cada envío puede suponer dos commits y dos pushes. El tiempo máximo del trabajo es de 45 minutos.
- Solo un 200 con ID de mensaje y canal coincidente se considera confirmado. Un 429 explícito permite reintentar con espera, hasta tres intentos totales. Las respuestas ambiguas, los 5xx y las desconexiones conservan la reserva. No se usa nonce, cuya ventana temporal no cubre una revisión tardía.
- Ante una reserva pendiente, detener las ejecuciones reales. Revisar el canal, autor, clave, hora UTC y registros. Si se confirma el mensaje, agregar su clave al historial existente en el mismo formato si falta. Separar el prefijo de feed de la clave registrada con :: y conservar la clave en el grupo correcto. Comprobar logs y rotación. La cola se filtrará por el historial en la próxima ejecución. Eliminar únicamente la reserva verificada en el mismo commit. Si se acredita que no llegó, liberar únicamente esa reserva y simular antes de reintentar. Si hay duda, mantener el bloqueo.
- Código 20 indica errores controlados. Revisar qué se guardó antes de reejecutar. Código 1 indica un bloqueo. Los reemplazos de archivo son atómicos individualmente. No hay una transacción conjunta entre Discord, Git y todos los archivos.
- Para revertir, detener envíos y reconciliar reservas. Revertir únicamente el código, conservando los últimos historiales y la cola. Las versiones anteriores desconocen las reservas. No volver a publicar con una versión anterior mientras quede una sin resolver.
