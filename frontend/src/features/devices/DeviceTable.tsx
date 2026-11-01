/** AVM-Geräte des Netzwerks (Inventar). */
import type { Device } from "../../api/types";
import { formatDateTime } from "../../shared/lib/labels";

const roleLabel = { master: "Master", repeater: "Repeater", none: "kein Mesh", unknown: "?" } as const;
const typeLabel = { router: "FRITZ!Box", repeater: "Repeater", powerline: "Powerline", unknown: "?" } as const;

export function DeviceTable({ devices }: { devices: Device[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" aria-label="AVM-Geräte">
        <thead className="text-left text-xs text-[var(--text-muted)]">
          <tr className="border-b border-[var(--border)]">
            <th className="py-2 font-normal">Modell</th>
            <th className="py-2 font-normal">Typ</th>
            <th className="py-2 font-normal">Mesh-Rolle</th>
            <th className="py-2 font-normal">FRITZ!OS</th>
            <th className="py-2 font-normal">IP-Adresse</th>
            <th className="py-2 font-normal">MAC-Adresse</th>
            <th className="py-2 font-normal">Zuletzt gesehen</th>
          </tr>
        </thead>
        <tbody className="tabular">
          {devices.map((device) => (
            <tr key={device.id} className="border-b border-[var(--border)] last:border-0">
              <td className="py-2 font-medium">{device.model ?? "?"}</td>
              <td className="py-2">{typeLabel[device.device_type]}</td>
              <td className="py-2">{roleLabel[device.mesh_role]}</td>
              <td className="py-2">{device.firmware_version ?? "?"}</td>
              <td className="py-2">{device.ip_address ?? "?"}</td>
              <td className="py-2">{device.mac}</td>
              <td className="py-2 text-[var(--text-secondary)]">{formatDateTime(device.last_seen)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
