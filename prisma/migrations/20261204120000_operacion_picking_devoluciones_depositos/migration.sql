-- CreateEnum: ClasificacionAlmacen
CREATE TYPE "ClasificacionAlmacen" AS ENUM ('VENTA', 'DEVOLUCIONES', 'DANADOS', 'CUARENTENA', 'TRANSITO');

-- AlterTable: Almacen (clasificacion y estado operativo de depositos)
ALTER TABLE "Almacen"
    ADD COLUMN "clasificacion" "ClasificacionAlmacen" NOT NULL DEFAULT 'VENTA',
    ADD COLUMN "permiteVenta" BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN "codigo" TEXT,
    ADD COLUMN "activo" BOOLEAN NOT NULL DEFAULT true;

-- AlterTable: DespachoReverso (control de revision por planificadores)
ALTER TABLE "DespachoReverso"
    ADD COLUMN "revisadoEn" TIMESTAMP(3),
    ADD COLUMN "revisadoPorId" TEXT;

ALTER TABLE "DespachoReverso"
    ADD CONSTRAINT "DespachoReverso_revisadoPorId_fkey"
    FOREIGN KEY ("revisadoPorId") REFERENCES "Usuario"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- destructivo-aprobado: tabla DespachoReverso pequena, indice para bandeja de devoluciones pendientes
CREATE INDEX "DespachoReverso_revisadoEn_idx" ON "DespachoReverso"("revisadoEn");

-- Indices de rendimiento para control de peso (DespachoItem) y cruce en lote de Guia de Facturas
CREATE INDEX IF NOT EXISTS "DespachoItem_despachoId_idx" ON "DespachoItem"("despachoId");
CREATE INDEX IF NOT EXISTS "Venta_empresa_numDoc_ltrim_idx" ON "Venta"("empresa", LTRIM("numDoc", '0'));
CREATE INDEX IF NOT EXISTS "DocumentoCobro_empresa_numero_ltrim_idx" ON "DocumentoCobro"("empresa", LTRIM("numero", '0'));
CREATE INDEX IF NOT EXISTS "DocumentoVenta_empresaId_numero_ltrim_idx" ON "DocumentoVenta"("empresaId", LTRIM("numero", '0')) WHERE "numero" IS NOT NULL;

-- CreateTable: GuiaCorrelativo
CREATE TABLE "GuiaCorrelativo" (
    "empresa" "Empresa" NOT NULL,
    "siguiente" INTEGER NOT NULL DEFAULT 1,

    CONSTRAINT "GuiaCorrelativo_pkey" PRIMARY KEY ("empresa")
);

-- CreateTable: GuiaRuta
CREATE TABLE "GuiaRuta" (
    "id" TEXT NOT NULL,
    "organizacionId" TEXT NOT NULL DEFAULT 'org-principal',
    "rutaId" TEXT NOT NULL,
    "empresa" "Empresa" NOT NULL,
    "numero" TEXT NOT NULL,
    "creadaEn" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "creadaPorId" TEXT,

    CONSTRAINT "GuiaRuta_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX "GuiaRuta_rutaId_empresa_key" ON "GuiaRuta"("rutaId", "empresa");
CREATE UNIQUE INDEX "GuiaRuta_empresa_numero_key" ON "GuiaRuta"("empresa", "numero");

ALTER TABLE "GuiaRuta"
    ADD CONSTRAINT "GuiaRuta_rutaId_fkey"
    FOREIGN KEY ("rutaId") REFERENCES "Ruta"("id") ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE "GuiaRuta"
    ADD CONSTRAINT "GuiaRuta_creadaPorId_fkey"
    FOREIGN KEY ("creadaPorId") REFERENCES "Usuario"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- CreateTable: AreaImputable
CREATE TABLE "AreaImputable" (
    "id" TEXT NOT NULL,
    "organizacionId" TEXT NOT NULL DEFAULT 'org-principal',
    "codigo" TEXT NOT NULL,
    "nombre" TEXT NOT NULL,
    "activa" BOOLEAN NOT NULL DEFAULT true,
    "orden" INTEGER NOT NULL DEFAULT 0,

    CONSTRAINT "AreaImputable_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX "AreaImputable_organizacionId_codigo_key" ON "AreaImputable"("organizacionId", "codigo");

-- CreateTable: MotivoDevolucionVenta
CREATE TABLE "MotivoDevolucionVenta" (
    "id" TEXT NOT NULL,
    "organizacionId" TEXT NOT NULL DEFAULT 'org-principal',
    "areaImputableId" TEXT NOT NULL,
    "nombre" TEXT NOT NULL,
    "activo" BOOLEAN NOT NULL DEFAULT true,

    CONSTRAINT "MotivoDevolucionVenta_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX "MotivoDevolucionVenta_areaImputableId_nombre_key" ON "MotivoDevolucionVenta"("areaImputableId", "nombre");

ALTER TABLE "MotivoDevolucionVenta"
    ADD CONSTRAINT "MotivoDevolucionVenta_areaImputableId_fkey"
    FOREIGN KEY ("areaImputableId") REFERENCES "AreaImputable"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- CreateTable: ClasificacionDevolucionVenta
CREATE TABLE "ClasificacionDevolucionVenta" (
    "id" TEXT NOT NULL,
    "organizacionId" TEXT NOT NULL DEFAULT 'org-principal',
    "empresa" "Empresa" NOT NULL,
    "codTipoDoc" TEXT NOT NULL,
    "numDoc" TEXT NOT NULL,
    "areaImputableId" TEXT NOT NULL,
    "motivoId" TEXT NOT NULL,
    "observacion" TEXT,
    "clasificadoPorId" TEXT,
    "clasificadoEn" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "ClasificacionDevolucionVenta_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX "ClasificacionDevolucionVenta_empresa_codTipoDoc_numDoc_key" ON "ClasificacionDevolucionVenta"("empresa", "codTipoDoc", "numDoc");
CREATE INDEX "ClasificacionDevolucionVenta_empresa_areaImputableId_idx" ON "ClasificacionDevolucionVenta"("empresa", "areaImputableId");
CREATE INDEX "ClasificacionDevolucionVenta_motivoId_idx" ON "ClasificacionDevolucionVenta"("motivoId");

ALTER TABLE "ClasificacionDevolucionVenta"
    ADD CONSTRAINT "ClasificacionDevolucionVenta_areaImputableId_fkey"
    FOREIGN KEY ("areaImputableId") REFERENCES "AreaImputable"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

ALTER TABLE "ClasificacionDevolucionVenta"
    ADD CONSTRAINT "ClasificacionDevolucionVenta_motivoId_fkey"
    FOREIGN KEY ("motivoId") REFERENCES "MotivoDevolucionVenta"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

ALTER TABLE "ClasificacionDevolucionVenta"
    ADD CONSTRAINT "ClasificacionDevolucionVenta_clasificadoPorId_fkey"
    FOREIGN KEY ("clasificadoPorId") REFERENCES "Usuario"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- Row Level Security por organizacion (consistente con 20261121120000_rls_organizacion)
ALTER TABLE "GuiaRuta" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "GuiaRuta" FORCE ROW LEVEL SECURITY;
CREATE POLICY "guia_ruta_organizacion_policy" ON "GuiaRuta"
    USING ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'))
    WITH CHECK ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'));

ALTER TABLE "AreaImputable" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "AreaImputable" FORCE ROW LEVEL SECURITY;
CREATE POLICY "area_imputable_organizacion_policy" ON "AreaImputable"
    USING ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'))
    WITH CHECK ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'));

ALTER TABLE "MotivoDevolucionVenta" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "MotivoDevolucionVenta" FORCE ROW LEVEL SECURITY;
CREATE POLICY "motivo_devolucion_venta_organizacion_policy" ON "MotivoDevolucionVenta"
    USING ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'))
    WITH CHECK ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'));

ALTER TABLE "ClasificacionDevolucionVenta" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "ClasificacionDevolucionVenta" FORCE ROW LEVEL SECURITY;
CREATE POLICY "clasificacion_devolucion_venta_organizacion_policy" ON "ClasificacionDevolucionVenta"
    USING ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'))
    WITH CHECK ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'));

-- Seed inicial editable: 5 areas imputables y 3 motivos realistas por area
INSERT INTO "AreaImputable" ("id", "organizacionId", "codigo", "nombre", "activa", "orden") VALUES
    ('area-ventas', 'org-principal', 'VENTAS', 'Ventas', true, 1),
    ('area-logistica', 'org-principal', 'LOGISTICA', 'Logística / Reparto', true, 2),
    ('area-almacen', 'org-principal', 'ALMACEN', 'Almacén', true, 3),
    ('area-calidad', 'org-principal', 'CALIDAD', 'Calidad / Planta', true, 4),
    ('area-cliente', 'org-principal', 'CLIENTE', 'Cliente', true, 5)
ON CONFLICT ("organizacionId", "codigo") DO NOTHING;

INSERT INTO "MotivoDevolucionVenta" ("id", "organizacionId", "areaImputableId", "nombre", "activo") VALUES
    ('mot-ventas-1', 'org-principal', 'area-ventas', 'Error en toma de pedido', true),
    ('mot-ventas-2', 'org-principal', 'area-ventas', 'Diferencia de precio o condiciones', true),
    ('mot-ventas-3', 'org-principal', 'area-ventas', 'Pedido duplicado o no solicitado', true),
    ('mot-logistica-1', 'org-principal', 'area-logistica', 'Entrega fuera de horario o tardía', true),
    ('mot-logistica-2', 'org-principal', 'area-logistica', 'Daño durante el transporte', true),
    ('mot-logistica-3', 'org-principal', 'area-logistica', 'Pérdida de cadena de frío en ruta', true),
    ('mot-almacen-1', 'org-principal', 'area-almacen', 'Despacho de producto equivocado', true),
    ('mot-almacen-2', 'org-principal', 'area-almacen', 'Faltante o sobrante en picking', true),
    ('mot-almacen-3', 'org-principal', 'area-almacen', 'Producto próximo a vencer en despacho', true),
    ('mot-calidad-1', 'org-principal', 'area-calidad', 'Producto vencido o mal estado', true),
    ('mot-calidad-2', 'org-principal', 'area-calidad', 'Defecto de empaque o sellado', true),
    ('mot-calidad-3', 'org-principal', 'area-calidad', 'Producto contaminado o fuera de estándar', true),
    ('mot-cliente-1', 'org-principal', 'area-cliente', 'Local cerrado o sin receptor', true),
    ('mot-cliente-2', 'org-principal', 'area-cliente', 'Cliente sin fondos o rechaza el cobro', true),
    ('mot-cliente-3', 'org-principal', 'area-cliente', 'Desistimiento o cancelación del cliente', true)
ON CONFLICT ("areaImputableId", "nombre") DO NOTHING;
