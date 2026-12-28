# Mapa del frontend y RPC de pagos — Santo Pecado 17-29

**Rama:** `feature/mesa-cuentas-flexibles`  
**Archivo inspeccionado:** `index.html`  
**Blob SHA inspeccionado:** `839942fcd89616c5260957261528095c24772257`  
**Alcance:** lectura del código. No se modificó el frontend, SQL, Supabase, producción ni GitHub Pages.

## 1. Flujo actual de facturación y pago

### Confirmar pago
La función `confirmOrderPayment(no)` (aprox. líneas 4372–4490) realiza:

1. Bloqueo local en memoria y `localStorage` por número de pedido.
2. Verificación de permiso `allowOrders`.
3. Recuperación del pedido y rechazo si ya aparece pagado.
4. Presentación de `showPaymentConfirmation(o)`, que solicita método y nota; para efectivo exige que el valor recibido cubra el total y calcula cambio.
5. Con Supabase activo, exige `centralId` y llama una de estas RPC:
   - Auth admin: `sp_confirm_order_payment(p_order_id,p_payment_method,p_notes)`.
   - Sesión local/PIN: `sp_confirm_order_payment_pin(p_order_id,p_username,p_pin_sha256,p_payment_method,p_notes)`.
6. Solo continúa si la respuesta central confirma `payment_status='pagado'`.
7. Actualiza la copia local, guarda auditoría, intenta abrir cajón y presenta soporte de pago.

**Conclusión:** el flujo actual es de pago total. El frontend no tiene UI ni lógica para registrar abonos, seleccionar productos por persona ni mantener saldo pendiente. No debe simularse un abono llamando a las RPC actuales: estas cierran el pedido y la cuenta de mesa.

### Cajón e impresión
- `spOpenCashDrawer(orderNo)` envía una solicitud al servicio local `http://127.0.0.1:17829/drawer/open`.
- El cajón solo se intenta abrir después de que la RPC central confirmó el pago.
- El recibo de éxito permite imprimir el soporte con `printOrder(order.no)`.
- Si falla el puente local, el código conserva el pago confirmado y muestra que el cajón quedó pendiente. No se debe volver a cobrar por un fallo de impresión/cajón.

## 2. Creación y continuación de cuentas de mesa

En el flujo de creación de pedido (aprox. líneas 1400–1465):
- Caja usa `sp_cashier_table_order_v1(p_username,p_pin_sha256,p_table_number,p_order,p_batch_key)`.
- QR usa `sp_create_or_append_table_order_v2(p_table_token,p_order,p_batch_key)`.
- Otros pedidos usan `sp_create_public_order(p_order)`.
- La interfaz guarda la referencia central devuelta y mantiene la cuenta padre para las rondas de mesa.
- En el panel de mesas, “Cobrar y cerrar” llama la misma `confirmOrderPayment` de pago total.

## 3. Ventas, caja y consultas

- `spGetCashSales(day)` llama `sp_get_cash_sales_by_pin(p_username,p_pin,p_from,p_to)`.
- `adminSalesByDate(date)` llama `sp_get_sales_for_date_by_pin(p_username,p_pin_sha256,p_date)`, y después consulta los productos de pedidos pagados.
- `adminStats()` llama `sp_get_stats_by_pin(p_username,p_pin_sha256,p_days)`.
- El cierre de caja que aparece en el fragmento de frontend calcula el efectivo esperado a partir de ventas consultadas, apertura y gastos; el registro de cierre local conserva el valor contado y diferencia. No se observó en este recorrido una llamada del frontend a `sp_close_cash_session_by_pin`; no se debe asumir que ese RPC alimenta el cierre visible sin seguir el resto del código y sus scripts externos.
- Los informes actuales están diseñados alrededor de ventas completas registradas en `sales`, no de un libro de abonos.

## 4. Anulaciones

- `spAnnulRegisteredSale(no)` llama `sp_annul_sale_by_pin(p_order_number,p_username,p_pin_sha256,p_reason)`. Solo dueño/admin. El frontend exige confirmación y motivo; luego vuelve a cargar ventas.
- `spCancelUnpaidOrder(orderNo)` llama `sp_cancel_unpaid_order_by_pin(p_order_number,p_username,p_pin_sha256,p_reason)`. Solo dueño/admin, para pedido sin pago.
- Las dos rutas deben integrarse con un futuro ledger: no borrar pagos confirmados. Si hay abonos, la cancelación simple de pedido pendiente no debe ser válida; se necesita un flujo de devolución/compensación explícito.

## 5. Riesgos y requisitos antes de implementar pagos parciales

1. No cambiar `payment_status` a `pagado` en un abono parcial: el trigger actual cierra la cuenta de mesa al pasar a pagado.
2. No insertar una fila `sales` por cada abono: `sales.order_number` es único y los informes interpretan la fila como venta final.
3. No confiar en el bloqueo del navegador como protección contra dos cajeros. La exclusión mutua y la idempotencia deben vivir en PostgreSQL.
4. El pago completo existente debe compartir el mismo bloqueo y libro de movimientos que los nuevos abonos, o podría competir con ellos.
5. La UI debe refrescar el saldo desde Supabase después de cada operación; no calcular saldo autoritativo solo en el navegador.
6. Abrir el cajón e imprimir un recibo de abono únicamente después de confirmación central; el recibo de abono debe distinguirse del recibo de pago final.
7. Reconciliar Caja por fecha de recaudo y Ventas por fecha de cierre de cuenta, evitando contar cada abono como una venta nueva.
8. Verificar también los scripts externos cargados por `index.html` antes de afirmar que todo el flujo de caja está cubierto.

## 6. Camino seguro para facturar hoy

- Mantener el flujo de pago total existente, sin cambios de esquema ni frontend.
- Confirmar el pago una sola vez y esperar la respuesta central.
- Si falla el cajón o la impresión, revisar el estado en Supabase/ventas antes de reintentar; no volver a confirmar el cobro.
- Si el pedido no aparece, no crear un segundo pedido de reemplazo hasta comprobar si el primero se guardó centralmente.
- Para mesas con pagos divididos, por ahora no registrar abonos parciales en el botón de pago completo. Usar un procedimiento manual de control de saldo fuera del POS solo si el responsable de caja lo documenta y verifica, sin marcar la cuenta como pagada hasta completar el total.

## 7. Próxima fase de desarrollo (no ejecutada)

1. Definir ledger de pagos y reversos con clave de idempotencia, importe, método, usuario, fecha, notas y referencia de caja.
2. Crear RPC transaccional de registrar pago/abono con `FOR UPDATE`, validación de saldo, autorización Auth/PIN y bloqueo de concurrencia.
3. Adaptar las dos RPC actuales de pago completo para usar el mismo ledger.
4. Ajustar trigger/cierre de mesa para cerrar solo con saldo cero y pago final.
5. Adaptar anulaciones, devoluciones, reportes, cierre de caja y recibos.
6. Resolver el constraint de mesas 1–10 frente a las 12 mesas habilitadas.
7. Probar en staging con casos de concurrencia, reintentos, devoluciones, impresión y conciliación antes de cualquier despliegue.

**Estado:** documento de análisis únicamente. No es migración SQL ni autorización para ejecutar cambios en producción.
