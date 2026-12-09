-- Solvencia/revision de credito en Pedido, plantillas calibrables de Forma Libre (Carta),
-- unicidad de numeroControl en documentos emitidos y permisos para roles granulares.

ALTER TABLE "Pedido"
    ADD COLUMN IF NOT EXISTS "aprobacionCreditoEstado" TEXT,
    ADD COLUMN IF NOT EXISTS "aprobacionCreditoPorId" TEXT,
    ADD COLUMN IF NOT EXISTS "aprobacionCreditoEn" TIMESTAMP(3),
    ADD COLUMN IF NOT EXISTS "aprobacionCreditoMotivo" TEXT,
    ADD COLUMN IF NOT EXISTS "saldoVencidoEvaluadoUsd" DECIMAL(20, 2),
    ADD COLUMN IF NOT EXISTS "fechaLimiteHeredada" DATE;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'Pedido_aprobacionCreditoPorId_fkey'
    ) THEN
        ALTER TABLE "Pedido"
            ADD CONSTRAINT "Pedido_aprobacionCreditoPorId_fkey"
            FOREIGN KEY ("aprobacionCreditoPorId") REFERENCES "Usuario"("id") ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS "PlantillaFormaLibre" (
    "id" TEXT NOT NULL,
    "organizacionId" TEXT NOT NULL DEFAULT 'org-principal',
    "empresaId" TEXT NOT NULL,
    "tipoDocumento" "TipoDocumentoVenta" NOT NULL,
    "anchoMm" DECIMAL(6, 2) NOT NULL DEFAULT 215.90,
    "altoMm" DECIMAL(6, 2) NOT NULL DEFAULT 279.40,
    "margenSuperiorMm" DECIMAL(6, 2) NOT NULL DEFAULT 42.00,
    "margenInferiorMm" DECIMAL(6, 2) NOT NULL DEFAULT 28.00,
    "margenIzquierdoMm" DECIMAL(6, 2) NOT NULL DEFAULT 12.00,
    "margenDerechoMm" DECIMAL(6, 2) NOT NULL DEFAULT 12.00,
    "imprimirEncabezadoEmpresa" BOOLEAN NOT NULL DEFAULT false,
    "configuracion" JSONB NOT NULL DEFAULT '{}'::jsonb,
    "actualizadoPorId" TEXT,
    "actualizadoEn" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "PlantillaFormaLibre_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX IF NOT EXISTS "PlantillaFormaLibre_empresaId_tipoDocumento_key"
    ON "PlantillaFormaLibre"("empresaId", "tipoDocumento");
CREATE INDEX IF NOT EXISTS "PlantillaFormaLibre_organizacionId_idx"
    ON "PlantillaFormaLibre"("organizacionId");

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'PlantillaFormaLibre_empresaId_fkey'
    ) THEN
        ALTER TABLE "PlantillaFormaLibre"
            ADD CONSTRAINT "PlantillaFormaLibre_empresaId_fkey"
            FOREIGN KEY ("empresaId") REFERENCES "EmpresaFiscal"("id") ON DELETE CASCADE ON UPDATE CASCADE;
    END IF;
END $$;

-- Row Level Security por organizacion
ALTER TABLE "PlantillaFormaLibre" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "PlantillaFormaLibre" FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'PlantillaFormaLibre' AND policyname = 'plantilla_forma_libre_organizacion_policy'
    ) THEN
        CREATE POLICY "plantilla_forma_libre_organizacion_policy" ON "PlantillaFormaLibre"
            USING ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'))
            WITH CHECK ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'));
    END IF;
END $$;

-- destructivo-aprobado: tabla pequena de documentos administrativos; unicidad de numeroControl en emitidos
CREATE UNIQUE INDEX IF NOT EXISTS "DocumentoVenta_empresaId_numeroControl_emitida_key"
    ON "DocumentoVenta"("empresaId", "numeroControl")
    WHERE "estado" = 'EMITIDA' AND "numeroControl" IS NOT NULL;

-- Permisos nuevos y asignacion por rol
INSERT INTO "Permiso" ("codigo", "modulo", "descripcion") VALUES
    ('gastos.ver', 'gastos', 'Consultar gastos y cargas cargadas'),
    ('gastos.cargar', 'gastos', 'Subir y confirmar cargas de gastos'),
    ('gastos.revertir', 'gastos', 'Revertir cargas de gastos'),
    ('gastos.resultados', 'gastos', 'Ver estado de resultados y margenes'),
    ('ventas.credito.revisar', 'ventas', 'Aprobar o dar de baja pedidos bloqueados por solvencia'),
    ('bancos.cuentas.ver', 'bancos', 'Consultar cuentas bancarias de tesoreria desde cobranzas')
ON CONFLICT ("codigo") DO NOTHING;

INSERT INTO "RolPermiso" ("rol", "permisoCodigo") VALUES
    ('GASTOS', 'gastos.ver'),
    ('GASTOS', 'gastos.cargar'),
    ('GASTOS', 'gastos.revertir'),
    ('FACTURACION', 'ventas.pedidos.ver'),
    ('FACTURACION', 'ventas.pedidos.crear'),
    ('FACTURACION', 'ventas.pedidos.anular'),
    ('FACTURACION', 'ventas.facturar'),
    ('FACTURACION', 'ventas.notas'),
    ('FACTURACION', 'ventas.documentos.ver'),
    ('FACTURACION', 'catalogo.ver'),
    ('FACTURACION', 'inventario.ver'),
    ('ALMACENISTA', 'inventario.ver'),
    ('ALMACENISTA', 'inventario.entradas'),
    ('ALMACENISTA', 'inventario.ajustar'),
    ('ALMACENISTA', 'catalogo.ver'),
    ('CONTADOR', 'fiscal.libros'),
    ('CONTADOR', 'ventas.documentos.ver'),
    ('CONTADOR', 'bancos.ver'),
    ('CONTADOR', 'inventario.ver'),
    ('CONTADOR', 'catalogo.ver'),
    ('CONTADOR', 'gastos.ver'),
    ('CONTADOR', 'gastos.resultados'),
    ('COBRANZAS', 'bancos.cuentas.ver')
ON CONFLICT DO NOTHING;
