import type { LucideIcon } from "lucide-react";
import Link from "next/link";

import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/table";
import { cn } from "@/lib/utils";

const TONES = {
  neutral: "bg-muted text-muted-foreground",
  brand: "bg-primary/10 text-primary",
  danger: "bg-destructive/10 text-destructive",
  warning: "bg-warning/15 text-[color-mix(in_oklch,var(--warning),black_35%)] dark:text-warning",
  success: "bg-success/10 text-success",
} as const;

export type KpiTone = keyof typeof TONES;

/** One figure with a label. Tiles in a row always share the same height. */
export function KpiCard({
  label,
  value,
  icon: Icon,
  tone = "neutral",
  href,
  hint,
  loading,
}: {
  label: string;
  value: string | number | undefined;
  icon: LucideIcon;
  tone?: KpiTone;
  href?: string;
  hint?: string;
  loading?: boolean;
}) {
  const body = (
    <Card
      className={cn(
        "flex h-full flex-col gap-2 p-3 transition-colors sm:flex-row sm:items-start sm:gap-3 sm:p-4",
        href && "hover:border-primary/40 hover:bg-muted/30",
      )}
    >
      <span className={cn("grid size-9 shrink-0 place-items-center rounded-lg", TONES[tone])}>
        <Icon className="size-[18px]" />
      </span>
      <div className="min-w-0">
        <p className="text-sm text-muted-foreground">{label}</p>
        {loading ? (
          <Skeleton className="mt-1.5 h-7 w-16" />
        ) : (
          <p className="mt-0.5 text-2xl font-semibold leading-tight tabular">{value ?? "-"}</p>
        )}
        {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
      </div>
    </Card>
  );
  return href ? (
    <Link href={href} className="block h-full rounded-lg focus-visible:outline-2 focus-visible:outline-ring">
      {body}
    </Link>
  ) : (
    body
  );
}

/** A titled group of KPI tiles. */
export function KpiGroup({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={cn("min-w-0", className)}>
      <h2 className="mb-2 text-sm font-medium text-muted-foreground">{title}</h2>
      {children}
    </section>
  );
}
