# Consulta el estado de RaspFan y toma una foto desde el chat

Usa [el control por voz desde un chat Custom](voice-control.md) para conectar la Pi con el nombre que elijas.

**Vista previa desde el código fuente, no validación de la aplicación instalada.**
RaspFan es real; Atlas y Nova siguen siendo simulados. Este cambio no incluye
un panel nuevo, instalador ni descubrimiento automático. Consulta la [guía de servos](servo-move.md).

## Ejecuta desde la raíz del repositorio

Sigue la [preparación del código fuente](../../getting-started.md) con Python y
`.[ui,test]`. Usa el Python y `rpicam-still` o `libcamera-still` existentes en la Pi;
no cambies paquetes globales ni servicios. Verifica `ssh JFan@RaspFan` con el perfil
normal de Windows. Mantén la comprobación estricta de claves; no copies claves
privadas, omitas verificaciones ni uses otro archivo de confianza del sandbox.

Copia `src/odessy/devices/raspfan_controller.py` a
`/home/JFan/.odessy-raspfan-servo-v1/controller.py`. Crea el directorio solo si no existe;
si existe, comprueba su propietario antes de reemplazar contenido. No ejecutes ni
importes los proyectos antiguos: pueden activar GPIO durante la inicialización.
El controlador usa solo la biblioteca estándar y se ejecuta por separado.
Consulta los comandos de copia en la [guía inglesa](../../devices/raspfan.md).

Inicia el servicio local con un directorio de estado aislado; no registra el token:

```powershell
$env:PYTHONPATH = "src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString("N")
python scripts/raspfan_preview.py --state-dir .verification/raspfan-preview --port 8876
```

En otra terminal configura **el mismo token temporal** y abre la entrada existente
que conecta la vista previa. Usa almacenes temporales de preferencias, proyectos
y diseño; no guardes el token en el perfil normal:

```powershell
cd apps/desktop
flutter pub get --offline
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8876 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

## Aprueba dentro del mismo chat

1. El indicador de solo lectura muestra cuatro dispositivos registrados: este
   equipo, Atlas y Nova simulados, y RaspFan real. No es un selector desplegable.
   Nombrar RaspFan selecciona ese dispositivo; una petición ambigua pregunta primero.
2. Escribe **How's RaspFan?**. Revisa `device.status`, el destino `raspfan`, su
   huella de confianza y los argumentos exactos. Pulsa **Allow once**. Lee el
   hostname real y la disponibilidad de la cámara. Consultar estado no toma fotos.
3. **Comprueba hacia dónde apunta la cámara antes de aprobar.** Escribe
   **Take a photo with RaspFan**, revisa `device.image` y el destino, y pulsa
   **Allow once**. El controlador recibe `camera.capture`; debe aparecer una
   sola foto PNG real de 320 x 240, no la imagen azul simulada de Nova.
4. Abre otro chat y vuelve desde **Recent**. El estado y la foto deben persistir
   sin despachar otro trabajo. Si aparece **Outcome unknown**, no reintentes
   automáticamente ni cambies de dispositivo.

La aprobación vincula sesión, dispositivo, operación, argumentos, conexión,
endpoint e identidad. Un fallo de conexión antes del handshake no despacha;
después del envío, la falta de confirmación persiste como `unconfirmed`.
Cancelar no significa que el remoto se haya detenido. La Pi no elige rutas del
portátil: Odessy valida y guarda bytes en el almacén ligado a la sesión/trabajo.
Límites: PNG de 8 bits, no entrelazado, 256 KiB y 1024 x 1024 como máximo.

## Cambia y comprueba

El adaptador está en `src/odessy/devices/raspfan.py`; el acceso al hardware, en
`src/odessy/devices/raspfan_controller.py`. La interfaz no depende del proveedor
del modelo. La vista previa usa un router determinista etiquetado, no demuestra
selección de destino por un modelo real. El JSON tipado v1 incluye versión,
ID de operación, plazo, argumentos vacíos y una lista fija de operaciones.

Desde la raíz:

```powershell
python -m pytest tests/test_raspfan.py tests/test_simulated_devices.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py tests/test_device_job_dec5_contract.py -q
python scripts/check_desktop_contracts.py --check
```

Con el servicio en ejecución, desde `apps/desktop` ejecuta la prueba nativa de
estado y reapertura. **Por defecto no toma una foto**:

```powershell
flutter test integration_test/raspfan_test.dart -d windows --no-pub --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8876 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN --dart-define=ODESSY_DEVICE_CAPTURE_DIR=C:/temp/odessy-raspfan-status
```

Solo tras comprobar la cámara y autorizar explícitamente la captura, añade
`--dart-define=ODESSY_RASPFAN_CAPTURE_APPROVED=true`. La prueba aprueba una foto y
comprueba su persistencia. Guarda las capturas de pantalla localmente: pueden
contener imágenes privadas. La prueba de estado no es aceptación completa de foto.
No se construye un instalador ni se añaden dependencias. Una versión publicada
sigue necesitando [verificación instalada](../../release-verification.md).

[English](../../devices/raspfan.md) · [简体中文](../../zh-CN/devices/raspfan.md)


[Servo movement / 舵机运动 / Movimiento del servo](servo-move.md): explicit simulation and supervised hardware acceptance.

El nuevo directorio necesita también `servo_plan.py` y `servo_controller.py` de `src/odessy/devices/`. Conserva el directorio anterior; consulta la [preparación supervisada](servo-move.md).
