/** Einrichtung: FRITZ!-Geräte suchen, Mesh Master wählen, Zugangsdaten hinterlegen. */
import { type FormEvent, useId, useState } from "react";

import { useDiscoveryScan, useRegisterNetwork } from "../../api/hooks";
import type { DiscoveredDevice } from "../../api/types";
import { Button, Card, ErrorBox, Spinner } from "../../shared/components/ui";

interface Props {
  onDone: (networkId: number) => void;
  onCancel?: () => void;
}

export function SetupWizard({ onDone, onCancel }: Props) {
  const [selected, setSelected] = useState<string | null>(null);

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-5 p-6">
      <header>
        <h1 className="text-2xl font-semibold">FRITZ!-Mesh einrichten</h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Die Analyse läuft vollständig lokal. Zugangsdaten werden in der
          Anmeldeinformationsverwaltung von Windows gespeichert – nicht in der App-Datenbank.
        </p>
      </header>
      <ScanStep onSelect={setSelected} selected={selected} />
      <CredentialsStep initialIp={selected ?? ""} onDone={onDone} />
      {onCancel && (
        <div>
          <Button variant="ghost" onClick={onCancel}>
            Abbrechen
          </Button>
        </div>
      )}
    </div>
  );
}

function ScanStep({
  selected,
  onSelect,
}: {
  selected: string | null;
  onSelect: (ip: string) => void;
}) {
  const { start, job } = useDiscoveryScan();
  const state = job.data?.state;
  const running = start.isPending || state === "queued" || state === "running";
  const devices = job.data?.result?.devices ?? [];
  const warnings = job.data?.result?.warnings ?? [];

  return (
    <Card
      title="1. Geräte im Netzwerk suchen"
      actions={
        <Button variant="primary" onClick={() => start.mutate()} disabled={running}>
          {state === "succeeded" ? "Erneut suchen" : "Netzwerk durchsuchen"}
        </Button>
      }
    >
      {running && (
        <div className="flex flex-col gap-2">
          <Spinner label={job.data?.message ?? "Suche läuft …"} />
          <progress
            className="h-2 w-full"
            max={1}
            value={job.data?.progress ?? 0}
            aria-label="Fortschritt der Suche"
          />
        </div>
      )}
      {start.isError && <ErrorBox error={start.error} title="Suche konnte nicht gestartet werden" />}
      {job.isError && <ErrorBox error={job.error} />}
      {state === "failed" && (
        <ErrorBox error={new Error(job.data?.error?.message ?? "Suche fehlgeschlagen")} />
      )}
      {state === "succeeded" && devices.length === 0 && (
        <p className="text-sm text-[var(--text-secondary)]">
          Keine FRITZ!-Geräte gefunden. Die IP-Adresse der FRITZ!Box kann unten auch direkt
          eingegeben werden (meist 192.168.178.1).
        </p>
      )}
      {devices.length > 0 && (
        <ul className="flex flex-col gap-2" aria-label="Gefundene Geräte">
          {devices.map((device) => (
            <DeviceOption
              key={device.mac ?? device.ip_address ?? device.model}
              device={device}
              selected={device.ip_address === selected}
              onSelect={onSelect}
            />
          ))}
        </ul>
      )}
      {warnings.map((warning) => (
        <p key={warning} className="mt-2 text-xs text-[var(--text-muted)]">
          Hinweis: {warning}
        </p>
      ))}
      {!running && state === undefined && (
        <p className="text-sm text-[var(--text-secondary)]">
          Sucht per SSDP, DNS (fritz.box) und – falls nötig – im eigenen Subnetz nach
          FRITZ!Boxen, Repeatern und Powerline-Adaptern.
        </p>
      )}
    </Card>
  );
}

function DeviceOption({
  device,
  selected,
  onSelect,
}: {
  device: DiscoveredDevice;
  selected: boolean;
  onSelect: (ip: string) => void;
}) {
  const ip = device.ip_address;
  return (
    <li>
      <button
        type="button"
        disabled={!ip}
        onClick={() => ip && onSelect(ip)}
        aria-pressed={selected}
        className={`flex w-full items-center justify-between rounded-lg border p-3 text-left text-sm transition ${
          selected
            ? "border-[var(--series-1)] bg-[var(--series-1)]/5"
            : "border-[var(--border)] hover:bg-black/5 dark:hover:bg-white/5"
        }`}
      >
        <span>
          <span className="font-medium">{device.model ?? device.friendly_name ?? "FRITZ!-Gerät"}</span>
          <span className="ml-2 text-[var(--text-secondary)]">
            {ip ?? "IP unbekannt"} · {device.mac ?? "MAC unbekannt"}
          </span>
        </span>
        <span className="text-xs text-[var(--text-muted)]">
          {device.firmware_version ? `FRITZ!OS ${device.firmware_version}` : ""}
        </span>
      </button>
    </li>
  );
}

function CredentialsStep({
  initialIp,
  onDone,
}: {
  initialIp: string;
  onDone: (networkId: number) => void;
}) {
  const register = useRegisterNetwork();
  const [ip, setIp] = useState(initialIp);
  const [lastInitial, setLastInitial] = useState(initialIp);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("Heimnetz");
  const ids = { ip: useId(), user: useId(), password: useId(), name: useId() };

  if (initialIp !== lastInitial) {
    setLastInitial(initialIp);
    setIp(initialIp);
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    register.mutate(
      { ip_address: ip.trim(), username: username.trim() || null, password, name: name.trim() || null },
      { onSuccess: (result) => onDone(result.network.id) },
    );
  };

  return (
    <Card title="2. Mit der FRITZ!Box verbinden">
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={submit}>
        <Field id={ids.ip} label="IP-Adresse">
          <input
            id={ids.ip}
            required
            value={ip}
            onChange={(e) => setIp(e.target.value)}
            placeholder="192.168.178.1"
            className={inputClass}
          />
        </Field>
        <Field id={ids.name} label="Name des Netzwerks">
          <input id={ids.name} value={name} onChange={(e) => setName(e.target.value)} className={inputClass} />
        </Field>
        <Field id={ids.user} label="FRITZ!Box-Benutzer" hint="leer = zuletzt angemeldeter Benutzer">
          <input
            id={ids.user}
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            className={inputClass}
          />
        </Field>
        <Field id={ids.password} label="Passwort">
          <input
            id={ids.password}
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={inputClass}
          />
        </Field>
        <p className="text-xs text-[var(--text-muted)] sm:col-span-2">
          Empfohlen: eigener FRITZ!Box-Benutzer mit der Berechtigung „FRITZ!Box Einstellungen“
          (für TR-064 erforderlich). Die App liest nur und ändert keine Einstellungen.
        </p>
        {register.isError && (
          <div className="sm:col-span-2">
            <ErrorBox error={register.error} title="Verbindung fehlgeschlagen" />
          </div>
        )}
        <div className="sm:col-span-2">
          <Button variant="primary" type="submit" disabled={register.isPending || !ip || !password}>
            {register.isPending ? "Verbinde …" : "Verbinden und einrichten"}
          </Button>
        </div>
      </form>
    </Card>
  );
}

const inputClass =
  "w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2 text-sm outline-none focus:border-[var(--series-1)]";

function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
        {hint && <span className="ml-1 font-normal text-[var(--text-muted)]">({hint})</span>}
      </label>
      {children}
    </div>
  );
}
