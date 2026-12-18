"use client";

import * as LabelPrimitive from "@radix-ui/react-label";
import { Eye, EyeOff } from "lucide-react";
import * as React from "react";

import { cn } from "@/lib/utils";
import { countryOptions } from "@/lib/countries";

const field =
  "flex w-full rounded-md border border-input bg-card px-3 text-sm shadow-xs transition-colors placeholder:text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-destructive";

/** Text input. `type="password"` adds an eye button that shows or hides what was typed. */
export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, type, ...props }, ref) => {
    const [visible, setVisible] = React.useState(false);
    if (type === "number") {
      // Scrolling the page while a number box has focus would otherwise change its value silently.
      return (
        <input
          ref={ref}
          type="number"
          className={cn(field, "h-9 py-1", className)}
          {...props}
          onWheel={(e) => {
            e.currentTarget.blur();
            props.onWheel?.(e);
          }}
        />
      );
    }
    if (type !== "password") {
      return <input ref={ref} type={type} className={cn(field, "h-9 py-1", className)} {...props} />;
    }
    const Icon = visible ? EyeOff : Eye;
    return (
      <div className="relative">
        <input ref={ref} type={visible ? "text" : "password"} className={cn(field, "h-9 py-1 pr-9", className)} {...props} />
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          disabled={props.disabled}
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          title={visible ? "Hide password" : "Show password"}
          className="absolute inset-y-0 right-0 flex w-9 items-center justify-center rounded-r-md text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring disabled:pointer-events-none"
        >
          <Icon className="size-4" aria-hidden />
        </button>
      </div>
    );
  },
);
Input.displayName = "Input";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => <textarea ref={ref} className={cn(field, "min-h-20 py-2", className)} {...props} />,
);
Textarea.displayName = "Textarea";

/** Native <select>: accessible, keyboard-friendly and trivially compatible with react-hook-form. */
export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, children, ...props }, ref) => (
    <select ref={ref} className={cn(field, "h-9 py-1 pr-8", className)} {...props}>
      {children}
    </select>
  ),
);
Select.displayName = "Select";

export const Label = React.forwardRef<
  React.ElementRef<typeof LabelPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof LabelPrimitive.Root>
>(({ className, ...props }, ref) => (
  <LabelPrimitive.Root ref={ref} className={cn("text-sm font-medium leading-none", className)} {...props} />
));
Label.displayName = "Label";

/**
 * Label + control + hint/error, wired for screen readers. A required field is marked with an
 * asterisk: pass `required`, or it is taken from the control's own `required` attribute.
 */
export function Field({
  label,
  htmlFor,
  error,
  hint,
  required,
  children,
  className,
}: {
  label: string;
  htmlFor: string;
  error?: string;
  hint?: string;
  required?: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  const childRequired = React.isValidElement<{ required?: boolean }>(children) && !!children.props.required;
  const isRequired = required ?? childRequired;
  return (
    // content-start: in a multi-column row, a neighbour's error message must not push this
    // field's label and input down. min-w-0: a long value can't widen the column.
    <div className={cn("grid min-w-0 content-start gap-1.5", className)}>
      {/* The asterisk is drawn by CSS: the input's own `required` is what screen readers announce. */}
      <Label htmlFor={htmlFor} className={cn(isRequired && "after:ml-0.5 after:text-destructive after:content-['*']")}>
        {label}
      </Label>
      {children}
      {error ? (
        <p id={`${htmlFor}-error`} className="text-xs text-destructive" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="text-xs text-muted-foreground">{hint}</p>
      ) : null}
    </div>
  );
}

/** Country picker that stores the two-letter ISO code but shows the country name. */
export const CountrySelect = React.forwardRef<HTMLSelectElement, React.ComponentProps<typeof Select>>(({ children: _c, ...props }, ref) => {
  const options = React.useMemo(() => countryOptions(), []);
  return (
    <Select ref={ref} {...props}>
      <option value="">Not specified</option>
      {options.map((o) => (
        <option key={o.code} value={o.code}>
          {o.name}
        </option>
      ))}
    </Select>
  );
});
CountrySelect.displayName = "CountrySelect";
