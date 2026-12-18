import {
  Activity,
  BarChart3,
  Boxes,
  ClipboardCheck,
  FileSearch,
  FlaskConical,
  KeyRound,
  LayoutDashboard,
  type LucideIcon,
  Package,
  PackageCheck,
  ShieldAlert,
  ShoppingCart,
  Thermometer,
  Truck,
  Users,
  Warehouse,
} from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Shown only if the user holds this permission (UX only; the API enforces it too). */
  perm?: string;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: "Overview",
    items: [{ href: "/dashboard", label: "Dashboard", icon: LayoutDashboard }],
  },
  {
    label: "Operations",
    items: [
      { href: "/inventory", label: "Inventory", icon: Boxes, perm: "inventory.read" },
      { href: "/batches", label: "Batches", icon: FlaskConical, perm: "batch.read" },
      { href: "/receiving", label: "Receiving", icon: PackageCheck, perm: "receipt.read" },
      { href: "/transfers", label: "Transfers & counts", icon: Truck, perm: "inventory.read" },
    ],
  },
  {
    label: "Procurement",
    items: [
      { href: "/purchase-orders", label: "Purchase orders", icon: ShoppingCart, perm: "purchase_order.read" },
      { href: "/suppliers", label: "Suppliers", icon: Users, perm: "supplier.read" },
    ],
  },
  {
    label: "Quality & compliance",
    items: [
      { href: "/approvals", label: "Approvals", icon: ClipboardCheck, perm: "approval.read" },
      { href: "/cold-chain", label: "Cold chain", icon: Thermometer, perm: "temperature.read" },
      { href: "/compliance", label: "Compliance", icon: ShieldAlert, perm: "compliance.read" },
      { href: "/audit", label: "Audit trail", icon: FileSearch, perm: "audit.read" },
    ],
  },
  {
    label: "Master data",
    items: [
      { href: "/products", label: "Products", icon: Package, perm: "product.read" },
      { href: "/warehouses", label: "Warehouses", icon: Warehouse, perm: "warehouse.read" },
    ],
  },
  {
    label: "Insights",
    items: [
      { href: "/reports", label: "Reports", icon: BarChart3, perm: "report.read" },
      { href: "/operations", label: "System health", icon: Activity, perm: "ops.manage" },
    ],
  },
  {
    label: "Administration",
    items: [
      { href: "/admin/users", label: "Users & roles", icon: Users, perm: "user.read" },
      { href: "/admin/api-keys", label: "API keys", icon: KeyRound, perm: "api_key.manage" },
    ],
  },
];
