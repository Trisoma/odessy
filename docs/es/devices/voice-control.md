# Controla por voz la cámara y el soporte de una Raspberry Pi

[English](../../devices/voice-control.md) | [简体中文](../../zh-CN/devices/voice-control.md) | **Español**

## Abre la aplicación de escritorio

Usa una compilación de Windows que incluya los controles de cámara y soporte. Si tienes el instalador público v0.5.0-alpha, abre la [vista previa desde el código](../getting-started.md). En **Settings**, configura el modelo y prueba el micrófono y los altavoces. Activa la escucha con la palabra configurada. Para usar inglés, mandarín o español, consulta [Voz multilingüe](../../setup/multilingual-voice.md).

![Monitor de Devices con datos de prueba](../../view/current/devices-odyssey.png)

*Vista previa desde el código con datos de prueba. Consulta la [galería](../../view/README.md) para conocer el origen de la captura.*

Las conexiones temporales de **Devices** usan el [monitor y el conector SSH existentes](../../setup/ssh-computers.md). Si el servicio no encuentra el monitor, indica la ruta del ejecutable compatible en `ODESSY_MONITOR_BIN` antes de abrir el escritorio. Usa una clave o un agente SSH y una entrada verificada en `known_hosts`. No aceptes una clave modificada para continuar.

## Prepara la Pi mientras estás a su lado

La comprobación solo lee el estado del controlador. No toma fotos, no inicia el servicio PWM y no mueve el soporte. La Pi puede seguir apagada hasta esta prueba supervisada.

Copia los tres archivos al directorio existente `$HOME/.odessy-raspfan-servo-v1/`. Ejecuta los comandos de OpenSSH desde la raíz del repositorio en Windows. Introduce la dirección SSH en formato `usuario@equipo` y el puerto configurado en la Raspberry Pi. Comprueba la clave del equipo por otra vía y detente si SSH la rechaza. Si falta el directorio remoto, créalo primero con ese usuario. Conserva la calibración y la base de datos de los servos.

```powershell
$pi = Read-Host 'Dirección SSH (usuario@equipo)'
$port = [int](Read-Host 'Puerto SSH')
scp -P $port -o StrictHostKeyChecking=yes src/odessy/devices/raspfan_controller.py "${pi}:.odessy-raspfan-servo-v1/controller.py"
scp -P $port -o StrictHostKeyChecking=yes src/odessy/devices/servo_plan.py src/odessy/devices/servo_controller.py "${pi}:.odessy-raspfan-servo-v1/"
```

En la Pi, comprueba que `pigs pigpv` devuelve la versión. Si no se puede conectar, restablece el servicio PWM con supervisión. Comprueba que ambos ejes tengan espacio para moverse, y revisa los sentidos y los límites calibrados. Establece físicamente la posición inicial y regístrala según los [pasos de calibración y referencia](servo-move.md). El registro no centra, mide ni mueve el soporte. Un reinicio, desplazamiento manual, cambio de calibración o movimiento no confirmado exige establecer de nuevo la referencia bajo supervisión.

## Pide, revisa y aprueba

1. Abre **Devices → Connect a device**. Introduce la dirección SSH y el puerto. Usa **Desk Camera** en **Device name** (o cualquier nombre único que vayas a decir) y conéctate. Abre el nuevo dispositivo en **Devices** y selecciona **Enable camera and mount**. Confirma y comprueba **Status**, **Photo** y **Calibrated motion**. Deja **Use for agent commands** desactivado: no hace falta acceso a la consola remota. Si falta una función, corrige la configuración y selecciona **Recheck capabilities**.
2. Abre un chat **Custom** y activa la escucha. Di la frase de activación configurada antes de cada petición. Cuando empiece la grabación, usa una de estas peticiones. Comprueba el dispositivo y la acción antes de pulsar **Allow once**. El consentimiento por voz no autoriza una foto ni un movimiento.

   | Di después de la frase de activación | Comprueba después de aprobar |
   | --- | --- |
   | “Turn Desk Camera left one small step.” | Un paso corto a la izquierda según la calibración y PWM apagado. |
   | “Take a photo with Desk Camera.” | Aparece una foto en el chat. Comprueba hacia dónde apunta la cámara antes de aprobar. |
   | “Desk Camera, nod twice.” | Dos movimientos de inclinación, vuelta del eje a su referencia y PWM apagado. |

3. Si la salida de voz está habilitada, escucha el resultado de cada acción. Abre el chat desde **Recent** y comprueba que los resultados siguen ahí sin repetir las acciones. En **Devices**, cambia **Desk Camera** a **Shelf Camera** y prueba el nombre nuevo. El anterior ya no debe encontrarse. Si dos dispositivos comparten nombre, cambia uno antes de volver a probar.
4. Para comprobar el rechazo, pide otra acción y elige **Reject**. Si aparece **Unconfirmed**, comprueba el equipo en persona; Odessy no repite la acción ni cambia de dispositivo. Elige **Disable camera and mount** para revocar el acceso sin conceder ni cambiar permisos de consola SSH. La habilitación y el nombre solo duran durante la sesión del servicio. Los resultados permanecen en el chat.

Con un modelo compatible con imágenes, pregunta **«¿Qué hay en esa foto?»** en el mismo chat de Custom. Odessy usa la última foto guardada que corresponda a la solicitud. Si el modelo se ejecuta en la nube, el proveedor recibe la foto para esa solicitud.

## Ensaya antes de grabar

En un mismo chat Custom, usa la palabra de activación para pedir una foto y luego un movimiento corto del soporte. Aprueba cada acción por separado con **Allow once**. Comprueba la foto real, el movimiento físico y, si la salida de voz está activa, la respuesta hablada. Vuelve a abrir el chat en **Recent** y confirma que ambos resultados siguen visibles. Si grabas con un segundo equipo SSH, conéctalo antes de la primera petición y comprueba que los dos siguen en **Devices**.

## Verifica sin la Pi

Desde la raíz del repositorio de código fuente, con las dependencias de prueba instaladas:

```powershell
python -m pytest -q tests/test_voice_device_control.py
python scripts/check_desktop_contracts.py --check
```

Las pruebas usan las rutas normales de activación y chat del escritorio con SSH, cámara y servos simulados. No verifican el micrófono, el hardware real ni el instalador.
