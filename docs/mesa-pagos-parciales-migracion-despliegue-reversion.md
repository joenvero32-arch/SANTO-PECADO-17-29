# Estrategia de migración, despliegue y reversión — pagos parciales de mesas

**Estado:** especificación preventiva; no es una migración SQL ni una instrucción para ejecutar en producción.  
**Rama:** `feature/mesa-cuentas-flexibles`

## 1. Hallazgos concretos del flujo actual

La revisión de `index.html` confirma que `confirmOrderPayment(no)`:

- Usa `SP_PAYMENT_CONFIRMING` y claves `localStorage` para evitar doble clic y doble operación dentro del mismo navegador.
- Llama a `sp_confirm_order_payment` para el administrador con sesión Supabase Auth o a `sp_confirm_order_payment_pin` para el flujo PIN.
- Considera éxito solo cuando la respuesta central devuelve `payment_status = 'pagado'`.
- Después actualiza el pedido local, registra auditoría local, guarda una clave de confirmación en `localStorage`, abre el cajón y muestra el recibo final.

Estos bloqueos del navegador no coordinan dos dispositivos ni sustituyen un bloqueo transaccional de PostgreSQL. La clave local de auditoría tampoco es un libro central. La garantía contra duplicados debe vivir en el backend y ser compartida por el flujo de pago completo y el nuevo flujo de abonos.

## 2. Arquitectura de transición

No reemplazar el pago completo de una sola vez. La transición propuesta es:

### Fase A — Preparación, sin cambios funcionales

- Identificar y respaldar definiciones actuales de RPC, triggers, constraints, políticas RLS y tablas involucradas.
- Registrar contratos y tipos de retorno actuales de las RPC de pago y reportes.
- Preparar datos ficticios representativos: mesa abierta, rondas agregadas, pago completo, métodos mixtos, anulación y sesiones de caja.
- Definir cómo se reconcilian los registros históricos que no tengan ledger de pagos. No inventar movimientos históricos ni migrarlos como si fueran pagos individuales.

### Fase B — Backend aislado

- Crear el ledger de pagos en el entorno de pruebas, con claves idempotentes únicas y referencias a pedido/cuenta.
- Definir estados explícitos para pagos confirmados y compensaciones/reembolsos.
- Crear RPC transaccionales con validación de permisos y sesión de caja.
- Serializar operaciones sobre la misma cuenta/pedido padre.
- Mantener las RPC antiguas disponibles durante la prueba, pero hacer que cualquier ruta que pueda cerrar una mesa respete el mismo bloqueo y las mismas reglas.
- Verificar RLS, privilegios EXECUTE y que el cliente no pueda insertar directamente pagos contables.

### Fase C — Reportes y caja

- Construir vistas/RPC de conciliación desde el ledger.
- Mantener separados recaudo por fecha de pago y venta por fecha de cierre.
- Comprobar que el cierre de caja incluya todos los recaudos por método y sesión.
- Comparar reportes nuevos y actuales con escenarios equivalentes antes de habilitar la interfaz.

### Fase D — Interfaz controlada

- Agregar acciones de abono y pago mixto solo después de que el backend supere las pruebas.
- Tras una confirmación central, actualizar pantalla, recibo e impresión; no asumir éxito por respuesta local.
- Si la impresión falla, ofrecer reimpresión del comprobante confirmado, sin repetir el RPC de pago.
- No abrir el cajón ni emitir recibo de pago final si el servidor no confirmó el resultado correspondiente.

## 3. Compatibilidad y orden de activación

El orden recomendado es **backend compatible → reportes → interfaz → activación gradual**.

La interfaz debe detectar si el backend de pagos parciales está disponible. Si no lo está, debe conservar el flujo de pago completo existente, no intentar llamar RPC inexistentes ni presentar un saldo calculado localmente como definitivo.

No activar una función a medias donde la UI permita abonos, pero Caja/Ventas sigan leyendo solo la venta final antigua. No cambiar los contratos de retorno de las RPC actuales sin auditar todos sus consumidores.

## 4. Plan de reversión

La reversión debe ser por etapas y no borrar el historial contable:

1. Desactivar la opción de abonos para nuevas operaciones mediante una bandera de servidor/administración validada.
2. Mantener lectura de cuentas que ya tengan abonos y permitir completar o resolver esas cuentas con el flujo de backend compatible.
3. No volver a marcar como pendiente una cuenta que ya está cerrada ni eliminar movimientos confirmados.
4. Si se revierte la interfaz, conservar la capacidad de consultar saldo, pagos y recibos de las cuentas abiertas.
5. Revertir cambios de RPC solo después de comprobar que ninguna cuenta abierta depende de ellas.
6. No borrar tablas ledger, pagos, auditorías ni compensaciones. Una migración de retirada de objetos se considera aparte y requiere revisión.
7. Confirmar al final que los totales de Caja, Ventas, saldo abierto y pagos netos siguen conciliando.

**Prohibido como reversión:** restaurar una copia antigua de datos sobre producción sin reconciliar operaciones nuevas; borrar pagos para “cuadrar”; marcar pedido como pagado desde el navegador; o ejecutar un rollback de esquema que destruya información de pagos parciales.

## 5. Lista de comprobación antes de producción

### Seguridad

- [ ] RLS revisada para todas las tablas nuevas.
- [ ] EXECUTE concedido solo a roles previstos.
- [ ] Validación de usuario/PIN dentro de la RPC, no solo en JavaScript.
- [ ] Autorización de operación y de caja comprobada en el servidor.
- [ ] Idempotencia única en base de datos.
- [ ] Bloqueo transaccional por cuenta/pedido padre.
- [ ] Restricción para impedir pagos mayores al saldo.
- [ ] Auditoría de usuario, fecha, método, importe y referencia.
- [ ] Reembolso/anulación con compensación trazable.

### Integridad contable

- [ ] Un solo pedido padre por cuenta.
- [ ] Una sola venta final por pedido padre.
- [ ] Suma de pagos netos + saldo = total vigente.
- [ ] Recaudos agrupados por fecha, método y sesión correctos.
- [ ] Efectivo y pagos electrónicos separados.
- [ ] Rondas nuevas recalculan el saldo sin perder abonos.
- [ ] Reporte de productos no duplica ítems.
- [ ] Cierre de caja cuadra con los movimientos del ledger.

### Operación y recuperación

- [ ] Pruebas de concurrencia desde dos sesiones/dispositivos.
- [ ] Pruebas de desconexión y reintento después de confirmar.
- [ ] Pruebas de impresión fallida y reimpresión.
- [ ] Prueba de regresión del pago completo.
- [ ] Prueba de apertura/cierre de caja.
- [ ] Prueba de domicilios, ventas y reportes no relacionados.
- [ ] Respaldo verificado y plan de reversión aprobado.
- [ ] Aprobación explícita del responsable antes de desplegar.

## 6. Criterio de salida

No se considera lista para producción hasta que todas las pruebas críticas pasen en entorno aislado, los informes nuevos concilien al peso, y se haya probado la reversión sin pérdida de pagos.

El proyecto Supabase de producción no debe utilizarse como entorno de ensayo. La disponibilidad/coste de staging debe verificarse antes de crear o activar recursos de pago. No se ha solicitado confirmación de coste ni se ha contratado un plan.

**Estado de este documento:** documentación preventiva. No modifica `index.html`, tablas, RPC, triggers, RLS, datos ni GitHub Pages.
