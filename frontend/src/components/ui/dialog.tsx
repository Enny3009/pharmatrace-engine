"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

/**
 * Dialog panel with an unsaved-changes guard.
 *
 * As soon as the user types or picks something inside the dialog it counts as edited. From then
 * on, clicking outside, pressing Escape or the close (X) button asks "Discard your changes?"
 * instead of silently throwing the input away. An untouched dialog closes normally. Explicit
 * Cancel buttons and a successful submit close it directly. The panel remounts on every open,
 * so the edited state starts fresh each time.
 */
export const DialogContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & { wide?: boolean }
>(({ className, children, wide, onPointerDownOutside, onEscapeKeyDown, ...props }, ref) => {
  const [edited, setEdited] = React.useState(false);
  const [confirming, setConfirming] = React.useState(false);
  const discardRef = React.useRef<HTMLButtonElement>(null);
  const keepRef = React.useRef<HTMLButtonElement>(null);

  const guard = (event: { preventDefault: () => void }) => {
    if (!edited) return;
    event.preventDefault();
    setConfirming(true);
  };

  React.useEffect(() => {
    if (confirming) keepRef.current?.focus();
  }, [confirming]);

  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/45 backdrop-blur-[2px]" />
      <DialogPrimitive.Content
        ref={ref}
        className={cn(
          "fixed left-1/2 top-1/2 z-50 grid max-h-[90vh] w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto rounded-xl border bg-card p-6 shadow-xl",
          wide ? "max-w-3xl" : "max-w-lg",
          className,
        )}
        onInput={() => setEdited(true)}
        onChange={() => setEdited(true)}
        onPointerDownOutside={(e) => {
          onPointerDownOutside?.(e);
          if (!e.defaultPrevented) guard(e);
        }}
        onEscapeKeyDown={(e) => {
          onEscapeKeyDown?.(e);
          if (e.defaultPrevented) return;
          if (confirming) {
            e.preventDefault();
            setConfirming(false);
            return;
          }
          guard(e);
        }}
        {...props}
      >
        {children}
        {confirming && (
          <div
            role="alertdialog"
            aria-label="Discard your changes?"
            className="sticky bottom-0 -mx-6 -mb-6 flex flex-col gap-3 border-t bg-card px-6 py-4 sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-sm">
              <span className="font-medium">Discard your changes?</span>{" "}
              <span className="text-muted-foreground">What you entered in this form will be lost.</span>
            </p>
            <div className="flex shrink-0 gap-2">
              <Button ref={keepRef} type="button" variant="outline" size="sm" onClick={() => setConfirming(false)}>
                Keep editing
              </Button>
              <Button type="button" variant="destructive" size="sm" onClick={() => discardRef.current?.click()}>
                Discard
              </Button>
            </div>
          </div>
        )}
        <DialogPrimitive.Close
          className="absolute right-4 top-4 rounded-sm opacity-70 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-ring"
          aria-label="Close"
          onClick={guard}
        >
          <X className="size-4" />
        </DialogPrimitive.Close>
        {/* Closes without the guard: used by "Discard". */}
        <DialogPrimitive.Close ref={discardRef} className="hidden" tabIndex={-1} aria-hidden />
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
});
DialogContent.displayName = "DialogContent";

export function DialogHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("grid gap-1.5 pr-6", className)} {...props} />;
}

export function DialogFooter({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)} {...props} />;
}

export const DialogTitle = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Title>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Title ref={ref} className={cn("text-base font-semibold", className)} {...props} />
));
DialogTitle.displayName = "DialogTitle";

export const DialogDescription = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Description>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Description ref={ref} className={cn("text-sm text-muted-foreground", className)} {...props} />
));
DialogDescription.displayName = "DialogDescription";
