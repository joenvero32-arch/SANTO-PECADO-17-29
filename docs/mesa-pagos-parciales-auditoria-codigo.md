# Auditoría del flujo actual para pagos parciales de mesas

**Rama:** `feature/mesa-cuentas-flexibles`  
**Archivo inspeccionado:** `index.html` en la rama de desarrollo  
**Estado:** auditoría de solo lectura. No se modificó el código de caja ni se ejecutó SQL.

## Hallazgos confirmados en el frontend

1. El flujo actual está centralizado en `confirmOrderPayment(no)`.
2. Antes de llamar al backend, el flujo presenta `showPaymentConfirmation(o)` y obtiene un único método de pago y una nota.
3. Con Supabase activo, llama a `sp_confirm_order_payment` para sesión Auth de administrador o a `sp_confirm_order_payment_pin` para la sesión validada por PIN.
4. El frontend solo acepta como éxito una respuesta cuyo `payment_status` sea exactamente `pagado`. Después actualiza el pedido local, registra la auditoría, solicita apertura del cajón y muestra el recibo.
5. El flujo usa bloqueos locales por pedido y una marca local de confirmación. Esas protecciones ayudan entre pestañas del mismo navegador, pero no sustituyen un bloqueo transaccional en PostgreSQL.
6. La operación actual representa el pago como liquidación total. No tiene un estado intermedio de saldo pendiente ni un historial de abonos.
7. El flujo actual actualiza una venta local asociada al pedido. Por tanto, cambiar únicamente el modal para aceptar varios medios no sería correcto: el backend y los reportes seguirían interpretando el pedido como una sola liquidación.

## Consecuencia técnica

No es seguro adaptar `confirmOrderPayment(no)` para registrar un abono parcial hasta que exista el ledger de pagos en Supabase y estén actualizadas las funciones de caja/ventas. En particular, no se debe llamar a las RPC actuales de pago completo para registrar un abono: su contrato actual exige dejar el pedido pagado y puede activar el cierre automático de la mesa.

Tampoco se debe marcar localmente `paymentStatus='pagado'`, abrir el cajón ni emitir un recibo de pago completo después de un abono parcial.

## Secuencia de implementación segura

### Etapa A — entorno aislado (bloqueante)
- Obtener una base Supabase de staging independiente. La rama de GitHub no aísla la base de datos.
- Confirmar que staging contiene una copia anonimizada y coherente del esquema actual.
- No ejecutar migraciones ni pruebas de escritura en el proyecto de producción.

### Etapa B — backend transaccional
- Añadir una tabla de pagos de cuenta de mesa, con importes positivos, método por pago, clave idempotente única, usuario que recibe y snapshot de productos cuando aplique.
- Crear RPC de consulta de cuenta, total, pagos y saldo.
- Crear RPC de registro de abono con bloqueo de la cuenta/pedido, validación de saldo, idempotencia y autorización equivalente a los controles actuales de Auth/PIN.
- Permitir que la cuenta siga abierta y reciba nuevas rondas cuando tenga saldo.
- Liquidar el pedido padre y cerrar la mesa únicamente cuando el saldo llegue a cero.
- Definir cómo se contabiliza cada abono en caja y ventas sin violar la unicidad de `sales.order_number` ni sumar dos veces el total final.

### Etapa C — frontend
- Añadir a la mesa las acciones «Cobrar productos seleccionados» y «Abonar valor».
- Para productos seleccionados, calcular el importe desde datos de pedido confiables y enviar al servidor la selección; el servidor debe validar cantidades, precios y saldo.
- Permitir varios abonos en una cuenta, cada uno con su propio método: efectivo, Nequi, Daviplata, Bancolombia, transferencia o tarjeta.
- Mostrar total, pagos recibidos por método y saldo pendiente.
- Abrir el cajón solo después de la confirmación del abono en servidor.
- Imprimir soporte individual del abono con importe, método y saldo restante. La precuenta debe mostrar el resumen completo.

### Etapa D — pruebas y habilitación
- Probar abonos mixtos, pagos por productos, reintentos, dos cajeros simultáneos, nuevas rondas, reversos y arqueo.
- Verificar que domicilios y pedidos no asociados a mesas continúan usando su flujo actual.
- Activar la función solo después de validar reportes y recibos en staging.

## Criterio de no regresión

Hasta que las etapas A–D estén completas, se conserva intacto el botón y el flujo actual de «Cobrar y cerrar». No se debe desplegar esta función a GitHub Pages ni conectar una interfaz experimental a la base de producción.
