# Corrección: rondas de mesa registradas desde el catálogo

Fecha: 2026-12-28

## Síntoma confirmado

El cajero selecciona productos desde el catálogo, termina el pedido y selecciona una mesa ocupada (por ejemplo, Mesa 1). El sistema creaba un pedido/cuenta nuevo en vez de anexar los productos a la cuenta abierta.

## Causa raíz

En `sendOrder()`, el flujo de caja local se identifica mediante `counterLocalOrder`, pero el contexto `SP_CASHIER_TABLE_CONTEXT` solo se activaba cuando el usuario entraba desde el botón de la tarjeta de mesa (`spStartCashierTable`). Cuando el cajero elegía la mesa directamente en checkout, el contexto estaba vacío y el código caía en `sp_create_public_order`.

La RPC `sp_cashier_table_order_v1` ya valida el usuario/PIN y delega en `sp_create_or_append_table_order_v2`, que busca y bloquea la cuenta abierta de la mesa, conserva el pedido padre y anexa los artículos como una nueva ronda. No se requiere una nueva tabla ni una migración SQL para esta corrección.

## Cambio aplicado en la rama de desarrollo

Archivo: `index.html`

Antes de la llamada a Supabase, si se trata de un pedido local en modo cajero y todavía no existe contexto de mesa, se inicializa `SP_CASHIER_TABLE_CONTEXT` con el número de mesa seleccionado en checkout. Así, el flujo existente usa `sp_cashier_table_order_v1` y conserva el mismo número de cuenta.

- Commit: `3ab53434bda94daf4b1cb575f3c73b721ec875f8`
- Blob SHA verificado: `00ad9b32e50186a83da228a799e4395791b03be5`
- Rama: `feature/mesa-cuentas-flexibles`

## Alcance y seguridad

- No se modificó la rama de producción ni GitHub Pages.
- No se ejecutó SQL ni se modificaron datos de producción.
- No se cambió el comportamiento de pedidos de clientes de la web: el fallback solo se activa cuando `counterLocalOrder` es verdadero.
- El pago/cierre sigue siendo el flujo existente de cuenta principal.

## Verificación pendiente

Se verificó que el cambio quedó guardado en GitHub y que la ruta posterior conserva la llamada a `sp_cashier_table_order_v1`, la identificación de `isCashierTableOrder` y la limpieza del contexto tras el registro. Falta una prueba funcional controlada en un entorno de pruebas: abrir una mesa, registrar una primera ronda, agregar otra ronda desde catálogo seleccionando la misma mesa, confirmar que ambas rondas devuelven el mismo `order_number`, que el total se acumula, que cada ronda genera su comanda y que el cobro cierra una sola cuenta.

No publicar en producción hasta completar esa prueba.


## Verificación estática adicional (2026-12-28)

Se volvió a leer el `index.html` de la rama y se ejecutaron 10 comprobaciones automáticas sobre el flujo de `sendOrder()`. Resultado: 10/10 comprobaciones aprobadas.

1. Detecta pedido local del cajero.
2. Valida el número de mesa antes de guardar.
3. Crea el contexto cuando la mesa se elige al final en checkout.
4. Guarda el número de mesa elegido.
5. El contexto de cajero llama a `sp_cashier_table_order_v1`.
6. El pedido público conserva su ruta separada.
7. El resultado se reconoce como cuenta de mesa.
8. Los pedidos de empleado no se envían a WhatsApp.
9. La confirmación informa que la ronda se agregó a la cuenta abierta.
10. El contexto se limpia después del envío.

Esta verificación es de código fuente; no simula una sesión real de navegador ni ejecuta la RPC contra PostgreSQL. La prueba funcional con datos sigue pendiente porque Supabase rechazó la creación de una rama aislada en el plan actual. No se usó ni se modificó la base de producción.
