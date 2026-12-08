# Mueve el soporte de la cámara de RaspFan desde el chat

Vista previa del escritorio desde el código fuente. Desde la raíz del repositorio y con el entorno Python de desarrollo (`.[ui,test]`), inicia el simulador explícito:

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString('N')
python scripts/raspfan_preview.py --simulate-servo --state-dir .verification/servo-manual --port 8877
```

En otra terminal desde `apps/desktop`, configura el mismo token temporal de forma privada y ejecuta:

```powershell
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8877 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

Pide **Turn RaspFan left three small steps, then right two.** Comprueba **Left × 3, then right × 2 on RaspFan**, el destino y los argumentos ordenados; pulsa **Allow once**. Deben confirmarse cinco pasos simulados: `left, left, left, right, right`. Reabrir el chat conserva el resultado sin ejecutar otra vez. Rechazar no envía nada. El enrutador es determinista; la prueba de transcripción usa la misma herramienta y aprobación, sin validar un micrófono ni un modelo real. El movimiento requiere aprobación inline.

Las terminales no comparten automáticamente el token recién creado. Detén la vista previa con Ctrl+C y elimina el token después. El simulador conserva la posición ordenada; usa otro directorio de estado para repetir la aceptación.

## Antes de probar el hardware

El operador debe observar el soporte y confirmar primero los sentidos y un recorrido conservador. Los scripts antiguos son solo referencia: pueden mover al arrancar. Los valores de `servo_simulation.py` no calibran el hardware. Este cambio no inicia pigpiod ni establece automáticamente una referencia física.

Con la confianza SSH estricta existente, copia solo `src/odessy/devices/raspfan_controller.py` como `controller.py`, `servo_plan.py` y `servo_controller.py` a `/home/JFan/.odessy-raspfan-servo-v1/`. Conserva `/home/JFan/.odessy-raspfan-v1/`. La nueva entrada fija sirve estado, cámara y servo. Sin calibración se rechaza el movimiento antes de enviar órdenes GPIO.

Crea `servo-config.json` allí con `revision`, `axes`, `step_seconds`, `max_duration`. Cada eje (`pan`, `tilt`) necesita `pin`, `minimum`, `maximum`, `step_us`, `positive_direction`. Pan usa GPIO17; tilt GPIO22. Los límites en microsegundos y el sentido positivo deben verificarse bajo supervisión: left/right para pan, up/down para tilt. El esquema admite pasos de 1–50 microsegundos, 0.05–0.5 segundos por paso y hasta 20 segundos totales; estos topes no certifican el recorrido del soporte.

Después de establecer y verificar físicamente la referencia, sustituye ambos valores y registra los pulsos conocidos:

```sh
python3 /home/JFan/.odessy-raspfan-servo-v1/controller.py --reference PAN_US TILT_US --confirm-supervised
```

El comando registra una referencia existente y no posiciona el soporte. La posición es ordenada, no medida. Reiniciar, cambiar la calibración, interrumpir el movimiento, perder su confirmación o desplazar manualmente el soporte exige otra referencia supervisada.

Ejecuta la vista previa sin `--simulate-servo`, con un directorio de estado nuevo y el puerto 8876; conecta el escritorio al mismo puerto. Verifica el estado antes de pedir una secuencia corta cuyos pasos intermedios quepan en el recorrido verificado. Revisa y acepta la aprobación única; el operador confirma sentido, orden y apagado PWM. Usa los cinco pasos solo si todos caben. Comprueba hacia dónde apunta la cámara antes de aprobar una foto aparte. Stop usa los controles existentes; solo la confirmación del controlador acredita la cancelación. Una desconexión después del envío queda `unconfirmed`, sin repetición automática.

## Cambiar y verificar

`servo_plan.py` valida todo el recorrido antes de energizar. `servo_controller.py` mantiene calibración, registro persistente, exclusión, cancelación y vigilancia PWM independiente. `raspfan.py` vincula la aprobación exacta al transporte. El modelo no recibe parámetros de pulsos. El protocolo sigue en versión 1 con una operación permitida adicional.

```powershell
python -m pytest tests/test_servo_move.py tests/test_raspfan.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py -q
python scripts/check_desktop_contracts.py --check
```

Desde `apps/desktop`, ejecuta `flutter analyze --no-pub` y `flutter test --no-pub`. La integración nativa admite `ODESSY_SERVO_SIMULATION=true`, con estado nuevo y los parámetros existentes de URL/token. Estas pruebas no califican wheel, instalador ni aplicación instalada. Movimiento físico, calibración, micrófono y modelo real requieren evidencia separada. Consulta también la [guía canónica](../../devices/servo-move.md).
