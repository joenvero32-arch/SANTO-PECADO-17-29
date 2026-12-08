# Activar apertura del cajón — Santo Pecado 17-29

Esta integración envía el pulso ESC/POS al cajón **solo después de que Supabase confirma el pago**. El navegador no puede controlar directamente un dispositivo USB; por eso se instala este pequeño puente en el mismo PC Windows donde está la impresora.

## Instalación (una sola vez)

1. Descarga estos archivos en una carpeta del PC de caja:
   - `santo-pecado-bridge.py`
   - `requirements-bridge.txt`
2. Instala Python 3 para Windows si el equipo no lo tiene.
3. Abre CMD en esa carpeta y ejecuta:

   ```bat
   py -m pip install -r requirements-bridge.txt
   ```

4. Inicia el puente:

   ```bat
   py santo-pecado-bridge.py
   ```

5. Deja esa ventana abierta mientras trabajas. El POS consulta el servicio local en `127.0.0.1:17829`.

## Configuración

La primera ejecución crea `bridge-config.json`. Por defecto usa la impresora predeterminada de Windows y el pin 2 del puerto de cajón (comando ESC/POS habitual).

Si el cajón no abre, confirma el modelo de impresora y consulta el manual para saber si el cajón está conectado al pin 2 o pin 5. Cambia `drawer_pin` a `0` (pin 2) o `1` (pin 5). No cambies otros valores sin probar.

Si el POS se publica desde otro dominio, cambia `allowed_origin` para que coincida exactamente con el dominio de GitHub Pages usado por el negocio.

## Prueba

Con el puente abierto, visita en el PC:

`http://127.0.0.1:17829/health`

Debe responder con `ok: true` y el nombre de la impresora predeterminada.

Luego confirma un pago de prueba real y pequeño. El POS intentará abrir el cajón después de recibir la confirmación de pago. Si el puente no está iniciado, el pago seguirá registrado y el recibo mostrará el botón para reintentar la apertura.

## Seguridad y límites

- El servicio escucha únicamente en `127.0.0.1`, no en la red local.
- Solo acepta solicitudes web desde el origen configurado.
- Guarda los números de pedidos cuyo pulso ya fue enviado para evitar repetirlo desde el mismo PC.
- No modifica ventas, cierres, inventario ni registros históricos.
- No borres `%LOCALAPPDATA%\\SantoPecadoBridge\\drawer_jobs.json` mientras haya pedidos recientes.
