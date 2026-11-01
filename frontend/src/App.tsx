/** App-Rahmen: Netzwerkauswahl, Einrichtung oder Dashboard. */
import { useState } from "react";

import { ConnectionError } from "./api/connection";
import { useNetworks } from "./api/hooks";
import { Dashboard } from "./features/dashboard/Dashboard";
import { SetupWizard } from "./features/setup/SetupWizard";
import { Button, ErrorBox, Spinner } from "./shared/components/ui";

export function App() {
  const networks = useNetworks();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);

  if (networks.isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner label="Verbinde mit dem lokalen Dienst …" />
      </div>
    );
  }
  if (networks.isError) {
    const title =
      networks.error instanceof ConnectionError
        ? "Keine Verbindung zum lokalen Dienst"
        : "Netzwerke konnten nicht geladen werden";
    return (
      <div className="mx-auto max-w-xl p-6">
        <ErrorBox error={networks.error} title={title} />
        <Button className="mt-3" onClick={() => networks.refetch()}>
          Erneut versuchen
        </Button>
      </div>
    );
  }

  const list = networks.data;
  const finishSetup = (id: number) => {
    setSelectedId(id);
    setAdding(false);
  };
  if (list.length === 0 || adding) {
    return <SetupWizard onDone={finishSetup} {...(adding ? { onCancel: () => setAdding(false) } : {})} />;
  }

  const current = list.find((n) => n.id === selectedId) ?? list[0];
  if (!current) return null;
  return (
    <div className="min-h-full">
      <nav className="border-b border-[var(--border)] bg-[var(--surface-1)]">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-6 py-3">
          <span className="font-semibold">FRITZ! Mesh Optimizer</span>
          <div className="flex items-center gap-2">
            {list.length > 1 && (
              <select
                aria-label="Netzwerk wählen"
                className="rounded-lg border border-[var(--border)] bg-transparent px-2 py-1.5 text-sm"
                value={current.id}
                onChange={(e) => setSelectedId(Number(e.target.value))}
              >
                {list.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </select>
            )}
            <Button variant="ghost" onClick={() => setAdding(true)}>
              + Netzwerk hinzufügen
            </Button>
          </div>
        </div>
      </nav>
      <main className="mx-auto max-w-7xl p-6">
        <Dashboard key={current.id} network={current} />
      </main>
    </div>
  );
}
