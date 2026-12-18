"use client";

import { Search, X } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/form-controls";
import { cn } from "@/lib/utils";

/**
 * The row of filters above a table. Wraps onto several lines in narrow windows instead of
 * squeezing controls, and offers "Clear filters" whenever any filter is set.
 */
export function FilterBar({
  children,
  isFiltered,
  onClear,
  className,
}: {
  children: React.ReactNode;
  isFiltered?: boolean;
  onClear?: () => void;
  className?: string;
}) {
  return (
    <div role="search" className={cn("flex flex-wrap items-center gap-2", className)}>
      {children}
      {isFiltered && onClear && (
        <Button type="button" variant="ghost" size="sm" onClick={onClear} className="text-muted-foreground">
          <X /> Clear filters
        </Button>
      )}
    </div>
  );
}

/**
 * Search box with a magnifier and a clear (×) button. Waits until typing pauses before
 * searching, and follows the value from the URL (so "Clear filters" empties it).
 */
export function SearchInput({
  value,
  onSearch,
  placeholder = "Search…",
  label = "Search",
  className,
}: {
  value: string;
  onSearch: (value: string) => void;
  placeholder?: string;
  label?: string;
  className?: string;
}) {
  const [text, setText] = React.useState(value);
  const latest = React.useRef(onSearch);
  latest.current = onSearch;

  React.useEffect(() => setText(value), [value]);
  React.useEffect(() => {
    if (text === value) return;
    const t = setTimeout(() => latest.current(text.trim()), 300);
    return () => clearTimeout(t);
  }, [text, value]);

  return (
    <div className={cn("relative min-w-56 flex-1 basis-64", className)}>
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
      <input
        type="search"
        aria-label={label}
        placeholder={placeholder}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") latest.current(text.trim());
        }}
        className="flex h-9 w-full rounded-md border border-input bg-card py-1 pl-8 pr-8 text-sm shadow-xs transition-colors placeholder:text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-search-cancel-button]:hidden"
      />
      {text && (
        <button
          type="button"
          aria-label="Clear search"
          onClick={() => {
            setText("");
            latest.current("");
          }}
          className="absolute right-1 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          <X className="size-4" />
        </button>
      )}
    </div>
  );
}

/** A filter dropdown with a sensible width that doesn't collapse in narrow windows. */
export const FilterSelect = React.forwardRef<HTMLSelectElement, React.ComponentProps<typeof Select>>(({ className, ...props }, ref) => (
  <Select ref={ref} className={cn("w-[calc(50%-0.25rem)] min-w-0 sm:w-auto sm:min-w-44", className)} {...props} />
));
FilterSelect.displayName = "FilterSelect";
