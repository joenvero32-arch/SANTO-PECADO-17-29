# Contrato técnico del backend: pagos parciales de mesas

**Proyecto:** Santo Pecado 17-29  
**Rama GitHub:** `feature/mesa-cuentas-flexibles`  
**Estado:** diseño previo a implementación. No es una migración ejecutable y no se ha aplicado a Supabase.

## 1. Estado del entorno

- El proyecto Supabase de producción está activo.
- La organización está en el plan Free.
- La consulta de ramas de Supabase devuelve únicamente la rama principal; no existe una rama de desarrollo aislada.
- Por seguridad, no se crearán tablas, funciones, triggers ni políticas en producción para probar esta función.

## 2. Modelo de cuenta

La unidad contable continúa siendo el pedido padre asociado a una mesa y su `table_accounts`. No se crean pedidos hijos ni subcuentas por comensal.

El ledger de pagos registra cada movimiento recibido. El saldo se obtiene en servidor:

`saldo = total_actual_del_pedido - SUM(pagos_confirmados_no_reversados)`

El total actual puede aumentar cuando se agregan nuevas rondas. El saldo nunca se guarda como un valor independiente que pueda quedar desactualizado.

## 3. Contratos RPC propuestos

Los nombres y parámetros siguientes son una propuesta para revisión; no existen todavía en la base de datos.

### `sp_get_table_account_balance`

Entrada:
- `p_order_id uuid`
- credenciales de autorización según el patrón existente (Auth o PIN).

Salida:
- `account_id`
- `order_id`
- `table_number`
- `order_total`
- `paid_total`
- `balance_due`
- `payment_status`
- lista ordenada de pagos confirmados, con fecha, valor, método, tipo y cajero.

### `sp_register_table_account_payment`

Entrada:
- `p_order_id uuid`
- `p_amount numeric`
- `p_payment_method text`
- `p_payment_kind text` (`custom_amount` o `selected_items`)
- `p_item_snapshot jsonb` (obligatorio para `selected_items`; debe incluir identificadores estables, cantidades y precios capturados)
- `p_idempotency_key uuid`
- `p_notes text`
- credenciales de autorización según el patrón existente (Auth o PIN).

Salida:
- identificador del pago
- importe confirmado
- total de cuenta vigente
- total pagado
- saldo pendiente
- estado de cuenta (`open` o `closed`)
- indicador de si el pago completó la cuenta.

## 4. Reglas obligatorias dentro de una única transacción

1. Validar identidad/rol o PIN usando el mismo mecanismo de autorización probado en las RPC actuales. No confiar en un nombre de usuario enviado libremente desde el navegador.
2. Buscar la cuenta abierta correspondiente al pedido.
3. Bloquear la fila de la cuenta/pedido con `SELECT ... FOR UPDATE` antes de calcular el saldo.
4. Consultar primero la clave idempotente. Si ya fue procesada, devolver el resultado existente sin insertar otro pago.
5. Recalcular total y pagos confirmados después de obtener el bloqueo.
6. Rechazar importes nulos, cero, negativos, método inválido o importe superior al saldo.
7. Para `selected_items`, validar en servidor que los productos y cantidades pertenecen al pedido y que los importes no superan el saldo. El navegador no es fuente confiable de precios.
8. Insertar un único movimiento de pago inmutable y registrar el usuario autenticado.
9. Si el saldo queda mayor que cero: conservar `orders.payment_status='pendiente'` y `table_accounts.status='open'`.
10. Si el saldo queda exactamente en cero: liquidar el pedido padre, registrar la venta compatible con la unicidad actual de `sales.order_number` y cerrar la cuenta en el mismo flujo transaccional.
11. No permitir que la RPC actual de pago completo y la nueva RPC compitan para liquidar una misma cuenta. El flujo de pago completo debe consultar el ledger y aplicar el mismo bloqueo.
12. No permitir borrar o editar pagos confirmados desde la interfaz de cajero. Un reverso requiere autorización administrativa, motivo, auditoría y efecto contable explícito.

## 5. Caja, ventas y recibos

Los reportes deben distinguir entre:
- **recaudo:** suma de movimientos efectivamente recibidos por método;
- **valor consumido:** total del pedido;
- **saldo por cobrar:** diferencia pendiente;
- **venta liquidada:** pedido cuyo saldo llegó a cero.

No se debe insertar una venta completa en `sales` por cada abono. Tampoco se debe sumar el total final del pedido encima de los abonos como si fueran recaudos adicionales.

Cada recibo de abono muestra el importe de ese movimiento, su método, el total de la cuenta y el saldo restante. La precuenta muestra el historial de pagos y el saldo, y no se presenta como comprobante de pago.

## 6. Matriz mínima de pruebas en staging

| Caso | Operación | Resultado esperado |
|---|---|---|
| A | Cuenta $180.000; efectivo $60.000 | saldo $120.000; mesa abierta |
| B | Transferencia $50.000 | saldo $70.000; mesa abierta |
| C | Pago final $70.000 | saldo $0; mesa cerrada una sola vez |
| D | Reintento con la misma clave | mismo pago devuelto; sin duplicado |
| E | Dos cajeros cobran simultáneamente | nunca saldo negativo |
| F | Nueva ronda de $30.000 con saldo pendiente | total y saldo aumentan $30.000 |
| G | Selección de productos/cantidades | importe validado en servidor |
| H | Pago superior al saldo | rechazado sin movimiento |
| I | Reverso de un pago | solo administrador; motivo y auditoría |
| J | Pedido no asociado a mesa | conserva el flujo actual |
| K | Cierre y reporte de caja | cada abono aparece una sola vez y bajo su método |
| L | Reintento de pago completo durante un abono | serializado; sin doble cobro |

## 7. Puerta de entrada para implementar

No escribir ni ejecutar la migración en el proyecto actual hasta disponer de una base staging aislada. Una rama GitHub no separa datos ni esquema de Supabase. Una vez habilitado staging, se debe generar la migración con Supabase CLI, revisar el SQL, ejecutar pruebas, consultar los issues/advisors y comparar reportes antes de considerar cualquier despliegue.
