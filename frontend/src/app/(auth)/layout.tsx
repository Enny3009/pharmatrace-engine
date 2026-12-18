import { ShieldCheck, Snowflake, Workflow } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_1.1fr]">
      <div className="relative hidden flex-col justify-between overflow-hidden bg-sidebar p-10 text-sidebar-foreground lg:flex">
        <div className="flex items-center gap-2">
          <span className="grid size-9 place-items-center rounded-lg bg-primary font-bold text-primary-foreground">PT</span>
          <span className="text-lg font-semibold text-white">PharmaTrace</span>
        </div>
        <div className="max-w-md space-y-6">
          <h2 className="text-3xl font-semibold leading-tight text-white">
            Every unit, every lot, every degree, accounted for.
          </h2>
          <ul className="space-y-4 text-sm">
            <li className="flex gap-3">
              <ShieldCheck className="mt-0.5 size-5 shrink-0 text-primary" />
              21 CFR Part 11 electronic signatures and a hash-chained, tamper-evident audit trail.
            </li>
            <li className="flex gap-3">
              <Snowflake className="mt-0.5 size-5 shrink-0 text-primary" />
              Cold-chain monitoring with automatic quarantine of affected batches.
            </li>
            <li className="flex gap-3">
              <Workflow className="mt-0.5 size-5 shrink-0 text-primary" />
              FEFO allocation, separation of duties and approval workflows built in.
            </li>
          </ul>
        </div>
        <p className="text-xs text-sidebar-muted">Designed around FDA 21 CFR Part 11 and EU GMP Annex 11 controls.</p>
        <div aria-hidden className="pointer-events-none absolute -right-24 -top-24 size-96 rounded-full bg-primary/15 blur-3xl" />
      </div>
      <div className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm">{children}</div>
      </div>
    </div>
  );
}
