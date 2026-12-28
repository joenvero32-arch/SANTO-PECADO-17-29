# Auditoría de seguridad, RLS y anulaciones para pagos parciales

**Fecha:** 2026-12-28  
**Proyecto:** `ghucwrrvqivmbogtcgcr`  
**Rama:** `feature/mesa-cuentas-flexibles`

> Revisión de solo lectura de catálogos PostgreSQL y definiciones de funciones. No se ejecutaron cambios SQL ni se modificaron permisos, políticas, funciones, triggers o datos.

## 1. RLS de tablas involucradas

Se verificó que RLS está habilitado en las siete tablas revisadas:

- `orders`
- `sales`
- `table_accounts`
- `table_order_batches`
- `order_items`
- `cash_sessions`
- `audit_logs`

Políticas encontradas en este conjunto:
- `orders`: SELECT y UPDATE para administrador mediante `is_admin()`.
- `sales`: SELECT para administrador mediante `is_admin()`.
- `order_items`: SELECT para administrador, comprobando pedido relacionado.
- `audit_logs`: SELECT e INSERT para administrador activo en `app_users`.

No aparecieron políticas para `table_accounts`, `table_order_batches` ni `cash_sessions` en la consulta. Con RLS habilitado y sin políticas, el acceso directo de roles sujetos a RLS queda denegado por defecto; las funciones privilegiadas pueden seguir operando según su propietario y contexto. Esto hace especialmente importante auditar cada función `SECURITY DEFINER` y sus grants.

RLS no estaba configurado como FORCE en estas siete tablas. Esto no es por sí solo un defecto: el propietario de tabla normalmente puede omitir RLS, y las funciones `SECURITY DEFINER` pueden ejecutarse con privilegios elevados. La mitigación debe centrarse en la autorización interna, el search_path fijo, el mínimo privilegio y los EXECUTE grants.

## 2. Hallazgo de EXECUTE grants

Las funciones inspeccionadas tienen distintos permisos de ejecución. Se observó EXECUTE concedido a `PUBLIC` en:

- `sp_confirm_order_payment`
- `sp_close_cash_session_by_pin`
- `sp_get_cash_sales_by_pin`
- `sp_get_sales_for_date_by_pin`
- `sp_annul_sale_by_pin`

También se observó EXECUTE para `anon` y `authenticated` en:

- `sp_confirm_order_payment_pin`
- `sp_cancel_unpaid_order_by_pin`
- `sp_create_or_append_table_order_v2`
- `sp_cashier_table_order_v1`
- `sp_get_stats_by_pin`

Y EXECUTE para `anon`/ `authenticated` en algunas RPC PIN de caja/mesa. El acceso EXECUTE no demuestra por sí solo que una llamada tenga éxito: las funciones PIN validan credenciales dentro del cuerpo. Sin embargo, deja las RPC invocables desde clientes anónimos y hace que la fortaleza del control interno, rate limiting y manejo de errores sea esencial.

**Recomendación:** antes de desplegar pagos parciales, definir una matriz explícita de quién puede ejecutar cada RPC y retirar permisos heredados de PUBLIC/anon donde no sean necesarios, concediendo únicamente a roles requeridos. No aplicar revocaciones genéricas: el frontend de caja utiliza flujos PIN y podría depender de llamadas anónimas. Validar primero los clientes, las llamadas y las credenciales. No cambiar grants durante esta auditoría.

## 3. Funciones de anulación

### `sp_annul_sale_by_pin`

Comportamiento actual comprobado:
- `SECURITY DEFINER`, propietario `postgres`, `search_path` fijado a `public, extensions`.
- Requiere número de pedido, usuario, PIN y motivo.
- Valida usuario admin activo en `local_users` o credencial activa en `local_admin_credentials`.
- Bloquea `orders` y `sales` con `FOR UPDATE`.
- Solo permite anular pedidos pagados y exige que exista fila de `sales`.
- Cambia `orders.payment_status` a `anulado`, añade observación, anota la venta y registra auditoría.
- No borra ni altera el importe original de `sales`.

**Decisión:** adaptar para el modelo de ledger. Debe bloquear cuenta/pedido, comprobar el historial de pagos, registrar una operación compensatoria/devolución cuando corresponda y preservar la trazabilidad. Cambiar el estado a anulado no devuelve automáticamente el dinero. Si el pedido tuvo pagos parciales o completos, la anulación debe exigir una política explícita de reembolso/compensación y método de devolución. La venta original no debe desaparecer.

### `sp_cancel_unpaid_order_by_pin`

Comportamiento actual comprobado:
- `SECURITY DEFINER`, propietario `postgres`, `search_path` fijado a `public, extensions`.
- Requiere PIN admin y motivo.
- Bloquea pedido con `FOR UPDATE`.
- Rechaza pedidos pagados o con fila en `sales`.
- Solo acepta `payment_status='pendiente'`.
- Marca `status='cancelado'` y `payment_status='anulado'`, añade observación y audita.

**Decisión:** adaptar para comprobar que no existan movimientos de pago en el ledger. Una cuenta con cualquier abono no puede cancelarse por esta ruta como si nunca hubiera recibido dinero. Debe redirigirse al flujo de anulación con devolución/compensación. También revisar cierre de `table_accounts`: el trigger observado cierra cuando el estado pasa a pagado, no cuando pasa a anulado; la RPC de cancelación no cierra explícitamente la cuenta. La rutina de creación de rondas trata pedidos cancelados como vínculo obsoleto y los cierra al intentar abrir otra ronda, pero no se debe depender de esa acción posterior para liberar la mesa.

## 4. Riesgos y decisiones para el ledger

1. Las anulaciones deben leer el ledger y bloquear los mismos registros en el mismo orden que las RPC de pago.
2. Se requiere una tabla de movimientos inmutables o con compensaciones, no borrar pagos ya confirmados.
3. Cada reembolso debe ser un movimiento compensatorio con su propio identificador idempotente, importe, método, operador, motivo y timestamp.
4. La suma de pagos menos reembolsos define el recaudo neto; no se debe tratar una anulación de pedido como devolución automática.
5. La RPC de cancelación de pedido pendiente debe rechazar si existe al menos un pago no compensado.
6. La RPC de anulación de venta debe rechazar si no se especifica cómo se devuelve/compensa el dinero recibido.
7. El trigger de cierre debe cerrar mesa solo en liquidación total normal o en una cancelación autorizada tras verificar que el saldo neto recibido es cero o que se completó la devolución.
8. Los recibos de abono y devolución deben conservar folio/ID de operación, usuario, fecha, método, importe y saldo posterior.
9. Los informes de Caja deben distinguir entradas de dinero y devoluciones por fecha/método; Ventas debe conservar la venta original y exponer su estado de anulación sin duplicar el valor como recaudo.
10. Añadir rate limiting/monitorización para RPC de PIN expuestas a anon/authenticated; evitar revelar si falló el usuario o el PIN por separado.

## 5. Matriz de cambios recomendados

| Elemento | Decisión | Condición |
|---|---|---|
| RLS en las siete tablas | Conservar | Revisar políticas al añadir tabla nueva; no abrir acceso directo innecesario. |
| Políticas de orders/sales/order_items/audit_logs | Conservar y revisar | Mantener admin-only salvo necesidad funcional demostrada. |
| Sin políticas en table_accounts/table_order_batches/cash_sessions | Conservar bloqueo directo | Acceso por RPC autorizadas; no crear políticas amplias para facilitar UI. |
| EXECUTE en PUBLIC/anon | Revisar y restringir | Solo tras mapear llamadas frontend y probar caja/QR/PIN. |
| `sp_annul_sale_by_pin` | Adaptar | Reembolso/compensación explícita, ledger, idempotencia y locks. |
| `sp_cancel_unpaid_order_by_pin` | Adaptar | Comprobar ledger vacío/neto cero y cerrar/liberar mesa de forma transaccional. |
| `sp_mark_table_account_paid` | Conservar con prueba | No cerrar por abono; cerrar solo al estado final. |
| Nueva RPC de pagos parciales | Crear en diseño | Validar permisos, saldo, idempotencia, locks y auditoría. |
| Nueva RPC de reembolso | Diseñar | Nunca borrar pagos; registrar reverso compensatorio. |

## 6. Siguiente secuencia segura

- Inventariar las llamadas frontend actuales a las RPC de pago, anulación, cancelación y caja.
- Especificar contrato del ledger, reembolso, cancelación y anulación.
- Crear matriz de EXECUTE por rol y por flujo real.
- Resolver las 12 mesas activas frente al constraint 1–10.
- Solo con staging aprobado, implementar migración versionada y pruebas de seguridad, concurrencia, caja y reversión.

**Estado:** auditoría documental. Producción no modificada.
