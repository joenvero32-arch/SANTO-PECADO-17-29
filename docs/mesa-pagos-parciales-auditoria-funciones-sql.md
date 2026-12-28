# Auditoría técnica de funciones SQL para pagos parciales en mesas

**Fecha de revisión:** 2026-12-28  
**Proyecto inspeccionado:** Supabase `ghucwrrvqivmbogtcgcr` (SANTO PECADO 17-29)  
**Rama documental:** `feature/mesa-cuentas-flexibles`

> Este documento refleja definiciones recuperadas mediante consultas de solo lectura a los catálogos de PostgreSQL. No se ejecutó DDL, DML ni se modificaron funciones, triggers, políticas, datos, producción o GitHub Pages. Las recomendaciones son diseño; no son migraciones ejecutables.

## 1. Hallazgos que cambian el diseño

1. **El trigger real de cierre de mesa es `trg_close_table_account_after_payment`**, sobre `orders`, y ejecuta `sp_mark_table_account_paid()`. Esta función cierra `table_accounts` cuando `payment_status` cambia a `pagado`. Existe además una función `sp_close_table_account_after_payment()`, pero no es la función conectada al trigger inspeccionado. No se debe modificar la función homónima pensando que controla el cierre.
2. **El primer abono no puede cambiar `orders.payment_status` a `pagado`.** Solo el último pago, cuando el saldo calculado por el servidor sea cero, debe hacerlo. De lo contrario el trigger cerrará la mesa.
3. **`sales` permite una sola fila por pedido:** `sales_order_number_key UNIQUE(order_number)`. Las dos RPC de pago completo insertan una venta por el total del pedido y hacen `ON CONFLICT ... DO NOTHING`. No representan varios recaudos. No se deben insertar abonos como filas adicionales en `sales` sin cambiar el modelo de conciliación.
4. **Las dos RPC de pago completo son vías de escritura independientes:** `sp_confirm_order_payment` (Auth) y `sp_confirm_order_payment_pin` (PIN). Ambas bloquean `orders` con `FOR UPDATE`, pero ambas marcan el pedido pagado y registran el total completo. Si se agrega una RPC de abono sin adaptar estas dos, se deja una ruta que puede saltarse el saldo pendiente.
5. **Inconsistencia de rango de mesas:** `sp_create_or_append_table_order_v2` y `sp_cashier_table_order_v1` validan mesas 1–12; el constraint real `orders_table_number_check` permite solo 1–10. Además, `sp_create_public_order` valida 1–12. Hay que resolver este desfase antes de ampliar o tocar el flujo de mesas; no se debe relajar el constraint a ciegas. Consulta de solo lectura a `table_qr_access`: las mesas 1–12 aparecen registradas y activas, por lo que las mesas 11 y 12 están habilitadas en esa tabla pero chocan con el constraint de `orders`.
6. **La cuenta única está representada por `table_accounts` + pedido padre `orders` + lotes `table_order_batches`.** El lote es idempotente por UNIQUE(account_id,batch_key). Las rondas adicionales crean un pedido temporal, mueven sus `order_items` e inventario al pedido padre y eliminan el temporal. La cuenta no debe dividirse en subcuentas.
7. **El reporte actual se basa en ventas finales, no en movimientos de recaudo.** `sp_get_cash_sales_by_pin`, `sp_get_sales_for_date_by_pin` y `sp_get_stats_by_pin` consultan `sales` y/o el estado final `orders.payment_status='pagado'`. No pueden mostrar correctamente pagos parciales solo con el esquema actual.
8. **`sp_close_cash_session_by_pin` no calcula el recaudo esperado.** Recibe `p_expected_amount` del cliente y lo persiste al cerrar la sesión. El cálculo que alimente ese parámetro debe incorporar los movimientos parciales por método y fecha, no duplicar el total de la venta final.

## 2. Matriz función por función

| Objeto | Comportamiento actual comprobado | Decisión recomendada |
|---|---|---|
| `sp_confirm_order_payment` | Autoriza admin Auth; bloquea pedido; marca pagado; inserta una fila `sales` por `orders.total`; audita el total. | **Adaptar** para que invoque el mismo núcleo transaccional de pagos que los abonos. El pago completo debe registrar el saldo restante, no un segundo total. |
| `sp_confirm_order_payment_pin` | Valida credenciales PIN local; bloquea pedido; marca pagado; inserta una venta por el total; audita. | **Adaptar junto con la RPC Auth**. No dejar una ruta PIN que pueda cerrar la cuenta ignorando abonos. Revisar coherencia de autorización: permite usuarios con `can_manage_orders`, no exige explícitamente `can_manage_cash`. |
| `sp_mark_table_account_paid` | Trigger function; al pasar a pagado cierra la cuenta abierta asociada al pedido. | **Conservar con semántica final**. Debe seguir cerrando únicamente al pago total; el nuevo núcleo solo cambia el estado al llegar saldo cero. |
| `sp_close_table_account_after_payment` | Función existente con lógica de cierre similar, pero no es el destino del trigger observado. | **No asumir que está activa**. Confirmar dependencias y grants antes de retirarla o cambiarla. |
| `sp_create_or_append_table_order_v2` | Serializa por mesa con advisory lock, busca cuenta abierta, aplica idempotencia de lote y añade rondas al pedido padre. | **Conservar y endurecer**: bloquear también la fila padre de forma coherente con pagos; impedir nuevas rondas si existe un pago iniciado/finalizado incompatible; verificar que nunca agregue productos después de cierre. Revalidar estado/saldo dentro de la transacción. |
| `sp_cashier_table_order_v1` | Valida usuario/PIN y permisos de gestionar pedidos/caja, obtiene token y llama a la RPC de append; luego actualiza canal/mesa. | **Conservar** con control de autorización y validación de estado coordinados con el núcleo. No debe abrir una segunda cuenta ni eludir un pago. |
| `sp_create_public_order` | Crea pedidos, descuenta inventario, crea movimientos y aplica promociones; acepta mesa local 1–12. | **Conservar**, pero revisar el límite de mesa 1–12 frente al constraint 1–10. No convertir pedidos temporales de rondas en ventas. |
| `sp_get_cash_sales_by_pin` | Lee `sales` por fecha de `sold_at`; filtra por usuario/admin y auditoría `Pago recibido`; devuelve un registro por pedido. | **Adaptar** para separar recaudos por fecha/método/usuario del resumen de cuentas cerradas. No usar solo `sales` para calcular caja. |
| `sp_get_sales_for_date_by_pin` | Lee `sales` y expone `s.total`, método único y estado final del pedido. | **Adaptar** para que la venta cerrada siga apareciendo una sola vez por valor total, mientras los abonos se consulten en un bloque/reporte de recaudos separado. |
| `sp_get_stats_by_pin` | Agrega conteos, totales y métodos desde `sales`; productos desde `order_items` de pedidos pagados. | **Adaptar**: estadísticas de ventas cerradas por un lado y recaudos por fecha/método por otro. Evitar sumar pagos parciales y venta total como si fueran dos ventas. |
| `sp_close_cash_session_by_pin` | Valida PIN, idempotencia del cierre local y guarda montos esperados/físicos recibidos del cliente. | **Conservar con verificación aguas arriba**. El monto esperado debe venir de una consulta transaccional y auditada que agregue los movimientos de caja correctos; la función actual no lo calcula. |
| `sp_loyalty_handle_order_change` | Trigger de fidelización cuando cambia estado/pago; exige pedido entregado y pagado para sellar. | **Conservar con prueba de regresión**. Un abono no debe generar sellos; el último pago puede activar el comportamiento existente una sola vez. |

## 3. Esquema actual relevante

### `orders`
Campos relevantes: `id`, `order_number`, `status`, `payment_status`, `payment_method`, `subtotal`, `discount`, `delivery_fee`, `total`, `table_number`, `order_channel`.

Constraint real: `payment_status IN ('pendiente','pagado','anulado')`. No existe estado `parcial` en el constraint actual. **No se recomienda añadirlo sin revisar todos los consumidores**, incluidos frontend, reportes, trigger de fidelización, anulaciones y funciones de pedidos.

### `sales`
Campos relevantes: `order_id`, `order_number` (único), `payment_method`, `total`, `sold_at`, `sold_by`, `notes`. Representa hoy una venta cerrada por pedido; no un libro de movimientos de pagos.

### `table_accounts` y `table_order_batches`
`table_accounts.order_id` es único; estados permitidos: open/closed/cancelled. `table_order_batches` tiene UNIQUE(account_id,batch_key) y UNIQUE(batch_number). Esta estructura soporta una cuenta padre con rondas, no múltiples subcuentas.

### `cash_sessions`
Tiene `opening_amount`, `expected_amount`, `physical_amount`, `difference`, `status`, `opened_by`, `observations`. No se observó un vínculo directo por clave foránea entre sesión y cada venta/recaudo en las columnas consultadas.

## 4. Arquitectura recomendada antes de tocar el frontend

1. Crear un ledger dedicado de pagos de cuenta de mesa, por ejemplo `table_account_payments`, con clave primaria UUID, `account_id`, `order_id`, importe positivo, método normalizado, fecha servidor, usuario/operador, nota y `idempotency_key` única. El nombre y columnas son propuesta, no existen.
2. Cada registro debe ejecutarse en una única transacción: bloquear primero la cuenta y después el pedido padre en un orden uniforme; comprobar que siguen abiertos y no anulados; calcular total vigente menos pagos válidos; validar importe ≤ saldo; insertar movimiento idempotente; recalcular saldo desde ledger; solo si saldo=0 actualizar pedido a `pagado` y crear/conciliar la venta final.
3. La RPC de pago completo debe registrar exactamente el saldo restante en el mismo ledger y compartir el mismo núcleo transaccional. No debe conservar una ruta alternativa de escritura directa.
4. Los abonos deben registrar el método real individualmente. `orders.payment_method` no puede representar por sí solo una cuenta con efectivo + Nequi + transferencia; puede quedar como resumen tipo `Mixto` al cierre, con detalle en ledger.
5. Si el pedido padre permite nuevas rondas después de un abono, el ledger debe seguir asociado a la misma cuenta/pedido y el saldo debe calcularse contra el total vigente. Se debe definir expresamente qué pasa si se intenta cambiar descuentos, quitar productos o anular productos después de recibir dinero: toda modificación debe bloquear cuenta/pedido y preservar la regla de que el importe ya recibido no supere el nuevo total. La opción más segura es restringir reducciones por debajo de lo abonado y requerir un flujo autorizado de devolución para diferencias.
6. La venta final `sales` se crea una sola vez cuando el saldo llega a cero. El ledger es fuente de verdad para recaudos; `sales` permanece como fuente de ventas cerradas para no romper reportes históricos.
7. Caja necesita consultas agregadas por fecha real de cada pago y método. Ventas debe continuar mostrando una sola venta final por pedido, con opción de detalle de abonos sin duplicar el total.
8. La UI debe imprimir recibo por cada abono confirmado por servidor y precuenta con total, pagos acumulados, métodos y saldo. Abrir cajón solo tras respuesta exitosa del servidor y según el método/operación aplicable.

## 5. Orden de trabajo y bloqueos

- **P0 — Resolver la discrepancia 1–10/1–12.** Verificado: `table_qr_access` tiene activas las mesas 1 a 12; el constraint de `orders` solo permite 1 a 10. Las mesas 11 y 12 pueden fallar al insertar el pedido padre. Confirmar que el negocio usa las 12 mesas y preparar una migración controlada del constraint antes de activar pagos parciales. No se modificó el constraint.
- **P1 — Diseñar ledger y funciones compartidas.** Definir constraints, índices, RLS/grants, idempotencia, locks, autorización Auth/PIN y respuesta de saldo.
- **P2 — Unificar pagos completos y parciales.** Adaptar ambas RPC de pago completo para que ninguna pueda marcar pagado sin registrar el saldo final en el ledger.
- **P3 — Adaptar consultas de Caja/Ventas/estadísticas y cierre de caja.**
- **P4 — Adaptar frontend e impresión.**
- **P5 — Pruebas de concurrencia, idempotencia, nuevas rondas, anulación/devolución, caja y regresión de fidelización en staging antes de producción.**

## 6. Pruebas obligatorias

- Dos terminales intentan abonar simultáneamente: nunca se acepta más que el saldo.
- Repetir la misma solicitud con la misma `idempotency_key`: un único movimiento.
- Repetir la solicitud con clave distinta: se valida el saldo restante de nuevo.
- Pago mixto (p. ej., efectivo + Nequi): detalle por método y saldo correcto.
- Abono parcial: pedido sigue `pendiente`, cuenta `open`, trigger no cierra.
- Último abono exacto: pedido pasa a `pagado`, se crea una sola venta y el trigger cierra la cuenta.
- Pago completo tradicional con saldo cero: misma ruta de ledger; sin doble venta.
- Añadir nueva ronda tras abono: misma cuenta y pedido padre; total y saldo recalculados.
- Intentar nueva ronda durante/cerca de cierre: transacción serializada, sin productos huérfanos.
- Anular o reducir cuenta por debajo del dinero recibido: bloquear y exigir devolución/ajuste auditado.
- Caja por día y método: suma de movimientos coincide con dinero recaudado, sin duplicar la venta final.
- Fidelización: ningún sello al abonar; como máximo uno cuando el pedido se entrega y queda totalmente pagado.

## 7. Límites de esta revisión

Se recuperaron definiciones completas de las nueve funciones solicitadas, la función real del trigger y la función de creación pública de pedidos, junto con los triggers activos observados y los constraints/columnas de las tablas clave. No se revisaron todavía todas las políticas RLS, privilegios EXECUTE, índices no asociados a constraints, funciones auxiliares de anulación/devolución, ni todos los consumidores frontend. Por eso este documento es una auditoría de dependencias del flujo de pago, no una autorización para ejecutar una migración.

**Estado final:** documentación solamente. Producción intacta.
