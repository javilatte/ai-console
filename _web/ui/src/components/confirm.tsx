// The console's own confirmation, in place of the browser's confirm(): same look as the rest, says what happens,
// and the safe answer is the one with focus. `ask()` resolves true only when the action button is pressed.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { RichButton } from "@/components/spell/rich-button";
import { GhostButton, Modal } from "@/components/ui";

export type Ask = {
  title: string;
  body?: ReactNode;
  action: string;
  danger?: boolean;
  cancel?: string;
};

type Pending = Ask & { resolve: (ok: boolean) => void };

let show: ((p: Pending) => void) | null = null;

export function ask(question: Ask): Promise<boolean> {
  return new Promise((resolve) => {
    if (!show) return resolve(false); // no host mounted: nothing is done without an answer
    show({ ...question, resolve });
  });
}

export function ConfirmHost() {
  const [pending, setPending] = useState<Pending | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const actionRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    show = (next) => setPending((current) => {
      current?.resolve(false); // a second question replaces the first, which counts as a no
      return next;
    });
    return () => { show = null; };
  }, []);

  useEffect(() => {
    if (pending) (pending.danger ? cancelRef : actionRef).current?.focus();
  }, [pending]);

  if (!pending) return null;
  const done = (ok: boolean) => {
    pending.resolve(ok);
    setPending(null);
  };
  return (
    <Modal title={pending.title} onClose={() => done(false)}>
      {pending.body && <div className="text-sm leading-relaxed text-muted-foreground flex flex-col gap-3">{pending.body}</div>}
      <div className="flex justify-end gap-2 mt-5">
        <GhostButton ref={cancelRef} onClick={() => done(false)}>{pending.cancel ?? "Cancelar"}</GhostButton>
        <RichButton ref={actionRef} size="sm" color={pending.danger ? "red" : "default"} onClick={() => done(true)}>
          {pending.action}
        </RichButton>
      </div>
    </Modal>
  );
}
