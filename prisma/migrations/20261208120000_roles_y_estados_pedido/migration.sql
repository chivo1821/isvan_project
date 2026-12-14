-- Nuevos roles granulares de usuario y estados de revision de credito para Pedido.
-- Va en migracion separada para que PostgreSQL confirme los valores de enum
-- antes de insertar filas en RolPermiso.

ALTER TYPE "RolUsuario" ADD VALUE IF NOT EXISTS 'GASTOS';
ALTER TYPE "RolUsuario" ADD VALUE IF NOT EXISTS 'FACTURACION';
ALTER TYPE "RolUsuario" ADD VALUE IF NOT EXISTS 'ALMACENISTA';
ALTER TYPE "RolUsuario" ADD VALUE IF NOT EXISTS 'CONTADOR';

ALTER TYPE "EstadoPedido" ADD VALUE IF NOT EXISTS 'PENDIENTE_REVISION_CREDITO';
ALTER TYPE "EstadoPedido" ADD VALUE IF NOT EXISTS 'RECHAZADO_CREDITO';
