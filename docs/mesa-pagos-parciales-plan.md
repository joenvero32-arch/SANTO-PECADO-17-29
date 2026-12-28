# Diseño: pagos parciales y combinados en una sola cuenta de mesa

## Objetivo funcional

La mesa conserva una única cuenta y un único pedido padre. No se crean subcuentas por persona. Se permite cobrar una parte de la cuenta mediante una de estas modalidades:

1. Seleccionar uno o varios productos (y sus cantidades) y registrar el importe correspondiente.
2. Registrar un abono por un valor libre cuando el cliente quiere completar el pago con otro medio.

Cada abono tiene su propio medio de pago: efectivo, Nequi, Daviplata, Bancolombia, transferencia o tarjeta. Una cuenta puede tener varios abonos y varios medios de pago.

## Reglas que no se pueden romper

- El total de la cuenta es el total acumulado de sus rondas de pedido.
- Saldo pendiente = total de la cuenta - suma de pagos confirmados.
- Un pago parcial no marca `orders.payment_status` como `pagado` y no cierra `table_accounts`.
- Solo cuando el saldo pendiente sea exactamente cero se marca el pedido padre como pagado y se cierra la cuenta de mesa.
- No se permite un abono mayor que el saldo pendiente.
- El servidor debe bloquear la fila de la cuenta/pedido durante el registro para evitar que dos cajeros cobren simultáneamente por encima del saldo.
- Cada pago debe tener clave idempotente para que reintentos de red no dupliquen dinero.
- Los pagos confirmados son inmutables para el cajero; correcciones/anulaciones requieren flujo administrativo auditado.
- Los pedidos nuevos pueden agregarse mientras haya saldo pendiente. El saldo se recalcula con el total actualizado.
- El cajón se abre solo si el pago se confirmó correctamente.
- La precuenta debe mostrar total, abonos por método, saldo pendiente y estado «PENDIENTE».
- El recibo de cada abono debe mostrar el valor recibido, el medio de pago y el saldo restante.

## Arquitectura de datos propuesta (no aplicada)

Crear una tabla hija, por ejemplo `table_account_payments`, vinculada al pedido padre y a `table_accounts`. Campos mínimos:

- `id` UUID primary key.
- `account_id` UUID foreign key a `table_accounts`.
- `order_id` UUID foreign key a `orders`.
- `amount` NUMERIC positivo.
- `payment_method` TEXT validado contra los medios existentes.
- `payment_kind` TEXT: `selected_items` o `custom_amount`.
- `item_snapshot` JSONB opcional con productos/cantidades seleccionados y sus importes al momento del cobro.
- `idempotency_key` UUID único.
- `received_by` UUID / usuario de aplicación, según el mecanismo de PIN vigente.
- `notes` TEXT y `created_at` TIMESTAMPTZ.

Los registros de pagos parciales deben ser la fuente de verdad para los abonos y el saldo. No insertar múltiples filas en `sales` con el mismo `order_number`: esa columna es única. Al completar la cuenta, conservar el registro final de venta compatible con el esquema actual y garantizar que los informes de caja/ventas sumen los abonos reales una sola vez, sin volver a sumar el total final como si fuera un cobro adicional.

## Integración requerida

Antes de desplegar la migración se deben actualizar y probar conjuntamente:

- RPC segura para registrar abonos (Auth admin y PIN).
- RPC de consulta de saldo y pagos de una cuenta.
- RPC actual de confirmación de pago completo, para que no pueda duplicar ni ignorar abonos.
- Trigger de cierre de mesa, para que solo se dispare al liquidar el saldo.
- Consultas de caja, ventas del día, estadísticas, arqueo y recibos. Actualmente varias consultan `sales` y asumen una sola transacción por pedido; deben adaptarse para reconocer los abonos.
- Interfaz de mesas: «Cobrar productos seleccionados», «Abonar valor», resumen de pagos y saldo.
- Impresión térmica de 80 mm y apertura de cajón solo tras confirmación del servidor.

## Pruebas obligatorias antes de producción

1. Cuenta de $180.000; abono efectivo $60.000; saldo $120.000; mesa sigue abierta.
2. Segundo abono por transferencia $50.000; saldo $70.000; mesa sigue abierta.
3. Abono final $70.000; saldo $0; una sola venta final y mesa cerrada.
4. Selección de productos con cantidades parciales; validar que el importe seleccionado no exceda el saldo.
5. Reintentar la misma clave de idempotencia; debe devolver el mismo resultado sin crear un segundo pago.
6. Dos cajeros intentando cobrar al mismo tiempo; nunca permitir saldo negativo.
7. Agregar una nueva ronda después de un abono; el total y saldo aumentan correctamente.
8. Cancelar/anular un pedido con pagos registrados; bloquear la operación normal y exigir reverso administrativo auditado.
9. Comparar reportes de Caja, ventas por método y cierre diario para garantizar que efectivo y transferencias se contabilicen por el valor recibido.
10. Verificar que los pedidos no relacionados con mesas continúen usando el flujo de pago actual sin cambios.

## Seguridad de despliegue

Este documento es una especificación de desarrollo. No se ha ejecutado DDL ni se han cambiado funciones, datos, políticas RLS o triggers en Supabase de producción. La migración solo debe probarse en una base de staging independiente o una rama Supabase habilitada; la rama de GitHub por sí sola no aísla la base de datos.
