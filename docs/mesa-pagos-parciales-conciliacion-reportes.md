# Conciliación de caja y reportes para pagos parciales de mesas

**Estado:** diseño y auditoría documental. No es código ejecutable ni migración SQL.  
**Rama:** `feature/mesa-cuentas-flexibles`  
**Alcance:** pagos parciales, pagos mixtos y cierre de una única cuenta por mesa.

## 1. Hallazgo en el frontend actual

La rama de trabajo conserva el flujo de pago completo:

- `confirmOrderPayment(no)` llama a `sp_confirm_order_payment` o `sp_confirm_order_payment_pin` y espera la confirmación del pago final.
- El listado de ventas por fecha consulta `sp_get_sales_for_date_by_pin` y después recupera los productos con `sp_get_paid_order_items_for_product_report`.
- Las estadísticas consultan `sp_get_stats_by_pin`; el detalle de medios de pago se presenta desde el arreglo `payments` devuelto por esa RPC.
- La consulta de ventas de caja usa `sp_get_cash_sales_by_pin`.
- La vista de mesas identifica una mesa activa por su pedido padre y muestra el total del pedido, con acciones de precuenta y cobro completo.

Por tanto, añadir un botón de abono sin modificar la fuente contable de las RPC actuales dejaría cifras incompletas o duplicadas. El navegador no debe calcular ni decidir el saldo definitivo.

## 2. Separar tres conceptos contables

El sistema debe distinguir explícitamente:

1. **Valor de la cuenta:** total vigente del pedido padre, incluidas las rondas agregadas y ajustes autorizados.
2. **Dinero recibido:** suma de movimientos de pago confirmados en el servidor, con fecha/hora, método, importe, usuario y referencia de idempotencia.
3. **Venta cerrada:** un único evento de cierre cuando el saldo llega a cero. No crear una venta final adicional por cada abono.

Fórmulas del servidor:

- `pagado_acumulado = SUM(pagos confirmados no anulados)`
- `saldo = MAX(total_cuenta - pagado_acumulado, 0)`
- `estado_cuenta = abierta` mientras `saldo > 0`; pasa a `cerrada` únicamente cuando `saldo = 0`.

Un abono nunca debe marcar el pedido padre como `pagado` ni activar el trigger de cierre existente.

## 3. Fuentes de verdad recomendadas

| Información | Fuente de verdad |
|---|---|
| Total de productos y rondas | Pedido padre y sus ítems en Supabase |
| Pagos parciales y mixtos | Ledger/tabla de pagos de la cuenta |
| Saldo pendiente | Cálculo transaccional en PostgreSQL |
| Cierre de la cuenta | Operación atómica del servidor |
| Venta final única | Registro de venta asociado al pedido padre |
| Caja por método y turno | Movimientos de pago con timestamp y sesión de caja |
| Productos vendidos | Ítems del pedido padre, contabilizados una sola vez |

No se debe usar el almacenamiento local como libro contable. Puede conservarse como caché de interfaz, nunca como autoridad para confirmar un abono.

## 4. Reglas de conciliación

### 4.1 Caja

Cada pago confirmado debe reflejarse una sola vez en el turno de caja correspondiente:

- Efectivo aumenta el efectivo esperado en caja.
- Nequi, Daviplata, Bancolombia/transferencia y tarjeta se registran en su medio respectivo, no como efectivo físico.
- Un pago mixto genera movimientos separados por método, cuya suma debe ser igual al importe total del movimiento de pago.
- Los abonos deben aparecer en el reporte de recaudos del día en que realmente se recibieron, aunque la cuenta se cierre después.
- La base inicial no es venta ni recaudo.
- Los reembolsos/anulaciones deben ser movimientos compensatorios auditables; nunca borrar el pago original.

### 4.2 Ventas

Para evitar doble conteo:

- El pedido padre genera una sola venta final cuando la cuenta se liquida.
- El importe de la venta final es el total definitivo de la cuenta, no la suma de una venta por cada abono.
- Los abonos se muestran como recaudos/medios de pago asociados a esa cuenta, no como tickets independientes.
- El informe de productos debe sumar los ítems del pedido padre una sola vez.
- Los reportes deben diferenciar **ventas cerradas por fecha de cierre** de **recaudos recibidos por fecha de pago**. No mezclar ambos criterios en una misma cifra sin rotularlos.

### 4.3 Cierre de caja

El cierre debe conciliar por separado:

- Base inicial.
- Recaudos en efectivo confirmados durante el turno.
- Recaudos electrónicos por método.
- Gastos y retiros registrados.
- Reembolsos/ajustes.
- Efectivo esperado y efectivo contado.
- Diferencia de caja.

La RPC de cierre debe calcular estos valores desde movimientos centrales y bloquear la sesión de caja durante la operación. No debe reconstruir recaudos parciales leyendo únicamente la tabla `sales`.

## 5. Cambios requeridos en RPC/reportes antes de tocar la interfaz

Los nombres siguientes son responsabilidades funcionales; los nombres finales y parámetros deben validarse con el esquema real antes de crear migraciones.

1. **Consulta de saldo de cuenta:** devuelve total vigente, pagos confirmados, saldo, estado y detalle de métodos.
2. **Registro transaccional de pago:** bloquea la cuenta/pedido padre, valida permisos, saldo y sesión de caja; inserta el movimiento de pago con clave idempotente; recalcula saldo; cierra solo si llega a cero.
3. **Pago completo existente:** debe usar el mismo bloqueo y libro de pagos, para que un cobro completo simultáneo no compita con un abono.
4. **Ventas por fecha:** conserva una fila por cuenta cerrada y suma productos una vez.
5. **Ventas por método/estadísticas:** define claramente si presenta valor vendido o dinero recaudado. Para desglose de métodos debe usar movimientos confirmados.
6. **Ventas de caja y cierre de caja:** deben usar pagos por sesión/fecha, no solo ventas finales.
7. **Anulación/reembolso:** debe validar que no se revierta dos veces y dejar trazabilidad del movimiento original.
8. **Precuenta y recibo:** la precuenta muestra total, abonos y saldo; cada abono confirmado imprime recibo propio; el recibo final indica total, acumulado y saldo cero.

## 6. Pruebas de aceptación y conciliación

Usar datos ficticios en un entorno aislado. Los valores de ejemplo son COP.

| Caso | Operación | Resultado obligatorio |
|---|---|---|
| 1 | Cuenta de $100.000; abono efectivo $30.000 | Saldo $70.000; mesa abierta; sin venta final |
| 2 | Segundo pago Nequi $20.000 | Saldo $50.000; dos pagos; mesa abierta |
| 3 | Pago mixto: efectivo $20.000 + transferencia $30.000 | Saldo $0; una venta final de $100.000; mesa cerrada |
| 4 | Repetir la misma clave idempotente | No duplica pago, caja ni auditoría |
| 5 | Dos cajeros intentan cobrar el saldo simultáneamente | Solo se acepta el movimiento válido; nunca saldo negativo |
| 6 | Agregar otra ronda tras un abono | Aumenta el total de la misma cuenta; conserva pagos previos y recalcula saldo |
| 7 | Intentar abonar más que el saldo | Rechazo claro; sin movimiento parcial ni cambios |
| 8 | Fallo al imprimir después de confirmar | Pago queda registrado una sola vez; se puede reimprimir el recibo |
| 9 | Pago electrónico | No aumenta efectivo esperado; sí el recaudo electrónico |
| 10 | Cerrar caja con abonos y ventas finalizadas | Recaudos por método coinciden con ledger; ventas cerradas no duplican abonos |
| 11 | Anular/reembolsar un pago | Movimiento compensatorio trazable; saldo y reportes coherentes |
| 12 | Usuario sin permiso o PIN inválido | Rechazo del servidor; no se inserta pago |

### Cuadre obligatorio

Para cada cuenta de prueba:

`total vigente = pagos confirmados netos + saldo pendiente`

Para cada sesión de caja:

`recaudos del turno = suma de movimientos confirmados asignados a esa sesión`

Para cada cuenta cerrada:

`número de ventas finales = 1`

Tolerancia de diferencias: **$0 COP** en pruebas automatizadas.

## 7. Secuencia segura de implementación

1. Crear un entorno de pruebas aislado y cargar datos ficticios.
2. Confirmar el esquema real de ventas, caja, permisos, auditoría y triggers.
3. Diseñar migración reversible y políticas RLS/EXECUTE; no desplegar todavía.
4. Implementar ledger y RPC transaccionales; revisar permisos y concurrencia.
5. Adaptar reportes y cierre de caja; ejecutar toda la matriz de pruebas.
6. Implementar UI de abonos y recibos después de aprobar backend y conciliación.
7. Hacer pruebas de regresión del pago completo, domicilios, ventas, cierre de caja, impresión y rondas de mesa.
8. Desplegar solo con respaldo, plan de reversión y autorización explícita.

## 8. Puerta de seguridad

El proyecto Supabase de producción no se debe usar para ensayar pagos, ni se deben ejecutar migraciones sobre él mientras no exista un entorno aislado. La organización consultada anteriormente estaba en plan Free y no tenía una rama de staging disponible. No se ha contratado ni activado un plan de pago.

**Estado de este documento:** análisis y especificación únicamente. No modifica tablas, RPC, triggers, RLS, datos de producción, `index.html` ni GitHub Pages.
