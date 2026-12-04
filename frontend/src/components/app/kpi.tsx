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
  tone?: keyof typeof TONES;
  href?: string;
  hint?: string;
  loading?: boolean;
}) {
  const body = (
    <Card className={cn("flex items-start gap-4 p-4 transition-colors", href && "hover:border-primary/40")}>
      <span className={cn("grid size-10 shrink-0 place-items-center rounded-lg", TONES[tone])}>
        <Icon className="size-5" />
      </span>
      <div className="min-w-0">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
        {loading ? (
          <Skeleton className="mt-1.5 h-7 w-16" />
        ) : (
          <p className="mt-0.5 text-2xl font-semibold tabular">{value ?? "-"}</p>
        )}
        {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
      </div>
    </Card>
  );
  return href ? (
    <Link href={href} className="rounded-lg focus-visible:outline-2">
      {body}
    </Link>
  ) : (
    body
  );
}
