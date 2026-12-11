import { PageHeader } from "@/components/layout/page-header";
import { ContactosRutasPanel } from "@/components/modules/usuarios/contactos-rutas-panel";
import { UsuariosTable } from "@/components/modules/usuarios/usuarios-table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { getUsuariosRaw, getVehiculosRaw } from "@/lib/mock-data";
import { getUsuarioActual } from "@/lib/session";

export default async function UsuariosPage() {
  const [usuarios, vehiculos, usuarioActual] = await Promise.all([
    getUsuariosRaw(),
    getVehiculosRaw(),
    getUsuarioActual(),
  ]);
  const esAdmin = usuarioActual?.rol === "ADMIN";
  return (
    <div className="space-y-6">
      <PageHeader
        title="Usuarios"
        subtitle="Personas con acceso al sistema"
        helpText="A un repartidor hay que asignarle un vehículo: solo verá la ruta activa de ese vehículo, y nada más de la operación."
      />
      {esAdmin ? (
        <Tabs defaultValue="equipo" className="space-y-4">
          <TabsList>
            <TabsTrigger value="equipo">Equipo</TabsTrigger>
            <TabsTrigger value="contactos-rutas">Teléfonos de vendedores por ruta</TabsTrigger>
          </TabsList>
          <TabsContent value="equipo">
            <UsuariosTable usuarios={usuarios} vehiculos={vehiculos} esAdmin={esAdmin} />
          </TabsContent>
          <TabsContent value="contactos-rutas">
            <ContactosRutasPanel />
          </TabsContent>
        </Tabs>
      ) : (
        <UsuariosTable usuarios={usuarios} vehiculos={vehiculos} esAdmin={esAdmin} />
      )}
    </div>
  );
}
