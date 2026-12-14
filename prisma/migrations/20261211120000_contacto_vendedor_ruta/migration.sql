-- Catalogo de contactos de vendedores por ruta (aplica a TRALOG e ISVAN)

CREATE TABLE IF NOT EXISTS "ContactoVendedorRuta" (
    "id" TEXT NOT NULL,
    "organizacionId" TEXT NOT NULL DEFAULT 'org-principal',
    "ruta" TEXT NOT NULL,
    "nombreVendedor" TEXT NOT NULL,
    "telefono" TEXT NOT NULL,
    "activo" BOOLEAN NOT NULL DEFAULT true,
    "actualizadoPorId" TEXT,
    "actualizadoEn" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "ContactoVendedorRuta_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX IF NOT EXISTS "ContactoVendedorRuta_organizacionId_ruta_key"
    ON "ContactoVendedorRuta"("organizacionId", "ruta");
CREATE INDEX IF NOT EXISTS "ContactoVendedorRuta_organizacionId_idx"
    ON "ContactoVendedorRuta"("organizacionId");

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ContactoVendedorRuta_actualizadoPorId_fkey'
    ) THEN
        ALTER TABLE "ContactoVendedorRuta"
            ADD CONSTRAINT "ContactoVendedorRuta_actualizadoPorId_fkey"
            FOREIGN KEY ("actualizadoPorId") REFERENCES "Usuario"("id") ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;
END $$;

-- Row Level Security por organizacion
ALTER TABLE "ContactoVendedorRuta" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "ContactoVendedorRuta" FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'ContactoVendedorRuta'
          AND policyname = 'contacto_vendedor_ruta_organizacion_policy'
    ) THEN
        CREATE POLICY "contacto_vendedor_ruta_organizacion_policy" ON "ContactoVendedorRuta"
            USING ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'))
            WITH CHECK ("organizacionId" = COALESCE(NULLIF(current_setting('app.organizacion_id', true), ''), 'org-principal'));
    END IF;
END $$;

-- Precarga idempotente de los 10 vendedores por ruta (telefono normalizado con 0 inicial)
INSERT INTO "ContactoVendedorRuta" ("id", "organizacionId", "ruta", "nombreVendedor", "telefono", "activo") VALUES
    ('cvr-r1', 'org-principal', 'R1', 'ROYER RUA', '04126247157', true),
    ('cvr-r2', 'org-principal', 'R2', 'DIOGENES MEZA', '04126247173', true),
    ('cvr-r3', 'org-principal', 'R3', 'DAYAN CORDERO', '04126247186', true),
    ('cvr-r4', 'org-principal', 'R4', 'JUAN ANDRES USECHE', '04126247148', true),
    ('cvr-r5', 'org-principal', 'R5', 'LORAINE MARTINEZ', '04126247172', true),
    ('cvr-r6', 'org-principal', 'R6', 'JOSE BLANCO', '04142570897', true),
    ('cvr-r7', 'org-principal', 'R7', 'GUSTAVO SERRANO', '04125671870', true),
    ('cvr-r8', 'org-principal', 'R8', 'GREGORY BARROS', '04122451499', true),
    ('cvr-r9', 'org-principal', 'R9', 'RUSBEL', '04125813092', true),
    ('cvr-11', 'org-principal', '11', 'DARVIN MOISES', '04125170192', true)
ON CONFLICT ("organizacionId", "ruta") DO NOTHING;
