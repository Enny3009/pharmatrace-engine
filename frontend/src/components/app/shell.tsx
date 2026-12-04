"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, LogOut, Menu, Monitor, Moon, Settings, Sun, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import * as React from "react";

import { NAV } from "@/components/app/nav";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/menus";
import { Skeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useMe, useSignOut } from "@/lib/auth";
import { ago, cn, humanize } from "@/lib/utils";

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { data: me } = useMe();
  const granted = new Set(me?.permissions ?? []);

  return (
    <nav aria-label="Main" className="flex h-full flex-col gap-5 overflow-y-auto px-3 py-4">
      <Link href="/dashboard" className="flex items-center gap-2 px-2" onClick={onNavigate}>
        <span className="grid size-8 place-items-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
          PT
        </span>
        <span className="text-[15px] font-semibold tracking-tight text-white">PharmaTrace</span>
      </Link>
      {NAV.map((group) => {
        const items = group.items.filter((i) => !i.perm || granted.has(i.perm));
        if (!me || items.length === 0) return null;
        return (
          <div key={group.label} className="grid gap-0.5">
            <p className="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-sidebar-muted">{group.label}</p>
            {items.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm text-sidebar-foreground/85 transition-colors hover:bg-sidebar-active hover:text-white",
                    active && "bg-sidebar-active font-medium text-white",
                  )}
                >
                  <item.icon className="size-4 shrink-0" />
                  {item.label}
                </Link>
              );
            })}
          </div>
        );
      })}
      {!me && (
        <div className="grid gap-2 px-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-6 bg-sidebar-active" />
          ))}
        </div>
      )}
    </nav>
  );
}

function NotificationBell() {
  const queryClient = useQueryClient();
  const count = useQuery({
    queryKey: ["notifications", "count"],
    queryFn: () => unwrap(api.GET("/api/v1/notifications/unread/count")),
    refetchInterval: 30_000,
  });
  const list = useQuery({
    queryKey: ["notifications", "recent"],
    queryFn: () => unwrap(api.GET("/api/v1/notifications/unread", { params: { query: { limit: 8 } } })),
    enabled: (count.data?.unread ?? 0) > 0,
  });
  const readAll = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/notifications/read-all")),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const unread = count.data?.unread ?? 0;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={`Notifications (${unread} unread)`} className="relative">
          <Bell />
          {unread > 0 && (
            <span className="absolute right-1 top-1 grid min-w-4 place-items-center rounded-full bg-destructive px-1 text-[10px] font-semibold text-white tabular">
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-96">
        <div className="flex items-center justify-between px-2 py-1.5">
          <span className="text-sm font-semibold">Notifications</span>
          {unread > 0 && (
            <Button variant="link" size="sm" className="h-auto p-0" onClick={() => readAll.mutate()}>
              Mark all read
            </Button>
          )}
        </div>
        <DropdownMenuSeparator />
        {unread === 0 && <p className="px-2 py-6 text-center text-sm text-muted-foreground">You are all caught up.</p>}
        {list.data?.items.map((n) => (
          <DropdownMenuItem key={n.id} asChild>
            <Link href="/notifications" className="flex flex-col items-start gap-0.5">
              <span className="flex w-full items-center justify-between gap-2">
                <span className="line-clamp-1 font-medium">{n.title}</span>
                <Badge tone={n.severity === "CRITICAL" || n.severity === "HIGH" ? "danger" : "neutral"}>
                  {humanize(n.severity)}
                </Badge>
              </span>
              <span className="line-clamp-2 text-xs text-muted-foreground">{n.message}</span>
              <span className="text-[11px] text-muted-foreground">{ago(n.created_at)}</span>
            </Link>
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/notifications" className="justify-center text-primary">
            View all notifications
          </Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const next = theme === "light" ? "dark" : theme === "dark" ? "system" : "light";
  const Icon = theme === "light" ? Sun : theme === "dark" ? Moon : Monitor;
  return (
    <Button variant="ghost" size="icon" onClick={() => setTheme(next)} aria-label={`Theme: ${theme ?? "system"}. Switch to ${next}`}>
      <Icon />
    </Button>
  );
}

function UserMenu() {
  const { data: me } = useMe();
  const signOut = useSignOut();
  const initials = me ? `${me.first_name[0] ?? ""}${me.last_name[0] ?? ""}` : "";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="flex items-center gap-2 rounded-md px-2 py-1 text-left hover:bg-muted" aria-label="Account menu">
          <span className="grid size-8 place-items-center rounded-full bg-accent text-xs font-semibold text-accent-foreground">
            {initials}
          </span>
          <span className="hidden leading-tight md:block">
            <span className="block text-sm font-medium">{me ? `${me.first_name} ${me.last_name}` : "…"}</span>
            <span className="block text-xs text-muted-foreground">{humanize(me?.role.name)}</span>
          </span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>
          {me?.email}
          <br />
          {me?.organization.name}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/settings">
            <Settings /> Account settings
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void signOut()}>
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const { data: me } = useMe();

  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 bg-sidebar lg:block">
        <Sidebar />
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/50" onClick={() => setMobileOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 bg-sidebar">
            <button className="absolute right-3 top-4 text-white" onClick={() => setMobileOpen(false)} aria-label="Close menu">
              <X className="size-5" />
            </button>
            <Sidebar onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b bg-background/85 px-4 backdrop-blur lg:px-6">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <Menu />
          </Button>
          <div className="min-w-0 flex-1 truncate text-sm text-muted-foreground">
            {me?.organization.name}
            {me && <span className="ml-2 font-mono text-xs">licence {me.organization.license_number}</span>}
          </div>
          <ThemeToggle />
          <NotificationBell />
          <UserMenu />
        </header>
        <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 px-4 py-6 lg:px-6">
          {children}
        </main>
      </div>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <div className="mt-1 text-sm text-muted-foreground">{description}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
