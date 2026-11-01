/** Grundbausteine der Oberfläche. */
import type { ButtonHTMLAttributes, ReactNode } from "react";

import { ApiError } from "../../api/client";
import { type Status, statusColorVar, statusText } from "../lib/quality";

export function Card({
  title,
  actions,
  children,
  className = "",
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-xl border border-[var(--border)] bg-[var(--surface-1)] p-5 ${className}`}
    >
      {(title || actions) && (
        <header className="mb-4 flex items-center justify-between gap-3">
          {title && <h2 className="text-base font-semibold">{title}</h2>}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

type ButtonVariant = "primary" | "secondary" | "ghost";

const variants: Record<ButtonVariant, string> = {
  primary: "bg-[var(--series-1)] text-white hover:brightness-110 disabled:opacity-50",
  secondary:
    "border border-[var(--border)] bg-[var(--surface-1)] hover:bg-black/5 dark:hover:bg-white/5 disabled:opacity-50",
  ghost: "text-[var(--text-secondary)] hover:bg-black/5 dark:hover:bg-white/5 disabled:opacity-50",
};

export function Button({
  variant = "secondary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  return (
    <button
      type="button"
      className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition ${variants[variant]} ${className}`}
      {...props}
    />
  );
}

export function Spinner({ label = "Wird geladen …" }: { label?: string }) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-sm text-[var(--text-secondary)]">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-[var(--axis)] border-t-[var(--series-1)]" />
      {label}
    </span>
  );
}

export function ErrorBox({ error, title = "Fehler" }: { error: unknown; title?: string }) {
  const message =
    error instanceof ApiError
      ? error.message
      : error instanceof Error
        ? error.message
        : "Unbekannter Fehler";
  const requestId = error instanceof ApiError ? error.problem.request_id : undefined;
  return (
    <div
      role="alert"
      className="rounded-lg border border-[var(--status-critical)]/40 bg-[var(--status-critical)]/5 p-3 text-sm"
    >
      <p className="font-semibold">⚠ {title}</p>
      <p className="mt-1 text-[var(--text-secondary)]">{message}</p>
      {requestId && <p className="mt-1 text-xs text-[var(--text-muted)]">Vorgangs-ID: {requestId}</p>}
    </div>
  );
}

const statusIcon: Record<Status, string> = {
  good: "●",
  warning: "▲",
  serious: "◆",
  critical: "✖",
  unknown: "○",
};

/** Statusanzeige: Farbe immer zusammen mit Symbol und Text. */
export function StatusBadge({ status, label }: { status: Status; label?: string }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs text-[var(--text-secondary)]">
      <span aria-hidden style={{ color: statusColorVar[status] }}>
        {statusIcon[status]}
      </span>
      {label ?? statusText[status]}
    </span>
  );
}
