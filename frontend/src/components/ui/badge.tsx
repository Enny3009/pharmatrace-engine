import { type VariantProps, cva } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
  {
    variants: {
      tone: {
        neutral: "border-border bg-muted text-muted-foreground",
        info: "border-info/30 bg-info/10 text-info",
        success: "border-success/30 bg-success/10 text-success",
        warning: "border-warning/40 bg-warning/15 text-[color-mix(in_oklch,var(--warning),black_35%)] dark:text-warning",
        danger: "border-destructive/30 bg-destructive/10 text-destructive",
        brand: "border-primary/30 bg-primary/10 text-primary",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, tone, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}

type Tone = NonNullable<BadgeProps["tone"]>;

/** One place that decides how every workflow status is coloured across the app. */
const STATUS_TONES: Record<string, Tone> = {
  // generic
  ACTIVE: "success",
  INACTIVE: "neutral",
  SUSPENDED: "danger",
  PENDING: "warning",
  APPROVED: "success",
  REJECTED: "danger",
  CANCELLED: "neutral",
  COMPLETED: "success",
  // batches
  RELEASED: "success",
  UNRELEASED: "warning",
  QUARANTINED: "danger",
  RECALLED: "danger",
  EXPIRED: "danger",
  // purchasing / receiving
  DRAFT: "neutral",
  PENDING_APPROVAL: "warning",
  PARTIALLY_RECEIVED: "info",
  RECEIVED: "success",
  INSPECTED: "info",
  ACCEPTED: "success",
  PARTIALLY_ACCEPTED: "info",
  PASSED: "success",
  FAILED: "danger",
  CONDITIONAL: "warning",
  // transfers
  IN_TRANSIT: "info",
  // incidents / excursions
  OPEN: "danger",
  ASSIGNED: "warning",
  INVESTIGATING: "warning",
  RESOLVED: "info",
  CLOSED: "neutral",
  // severities
  LOW: "neutral",
  MEDIUM: "warning",
  HIGH: "danger",
  CRITICAL: "danger",
  // readings
  NORMAL: "success",
  WARNING: "warning",
  EXCURSION: "danger",
  UNDER_REVIEW: "warning",
  PROCESSING: "info",
  PROCESSED: "success",
  SENT: "success",
  DEAD: "danger",
};

export function StatusBadge({ status, className }: { status: string | null | undefined; className?: string }) {
  if (!status) return null;
  const label = status.replace(/_/g, " ").toLowerCase();
  return (
    <Badge tone={STATUS_TONES[status] ?? "neutral"} className={cn("capitalize", className)}>
      {label}
    </Badge>
  );
}
