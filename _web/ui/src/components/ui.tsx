// Small pieces shared by the views. Spell provides the buttons, badges and inputs; these only lay things out.
import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    // Escape closes only the dialog on top: a confirmation over Settings must not close both.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const open = document.querySelectorAll('[role="dialog"]');
      if (open[open.length - 1] === ref.current) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 backdrop-blur-sm p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <section ref={ref} role="dialog" aria-modal="true" aria-label={title} className={cn("w-full rounded-2xl bg-card border border-border shadow-2xl max-h-[85dvh] overflow-y-auto", wide ? "max-w-2xl" : "max-w-md")}>
        <header className="flex items-center justify-between px-5 pt-5 pb-3">
          <h2 className="text-2xl">{title}</h2>
          <button type="button" onClick={onClose} aria-label="Cerrar" className="rounded-full p-1.5 text-muted-foreground hover:bg-muted">
            <X size={18} />
          </button>
        </header>
        <div className="px-5 pb-5">{children}</div>
      </section>
    </div>
  );
}

export function GhostButton({ className, ...props }: React.ComponentProps<"button">) {
  return (
    <button
      type="button"
      className={cn("inline-flex items-center gap-1.5 rounded-md px-2.5 h-8 text-sm text-muted-foreground hover:text-foreground hover:bg-muted disabled:opacity-40 disabled:pointer-events-none transition-colors", className)}
      {...props}
    />
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "warn" | "bad" | "ok"; children: ReactNode }) {
  const tones = {
    info: "bg-muted text-foreground",
    ok: "bg-emerald-50 text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200",
    warn: "bg-amber-50 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200",
    bad: "bg-red-50 text-red-900 dark:bg-red-950/40 dark:text-red-200",
  };
  return <div role={tone === "bad" ? "alert" : "status"} className={cn("rounded-lg px-3.5 py-2.5 text-sm", tones[tone])}>{children}</div>;
}
