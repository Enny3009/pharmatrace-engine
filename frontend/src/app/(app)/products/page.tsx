"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MoreHorizontal, Plus, Snowflake } from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { DeleteDialog, type DeleteTarget, SelectCheckbox, SelectionBar, useSelection } from "@/components/app/bulk-delete";
import { ReasonDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FilterBar, FilterSelect, SearchInput } from "@/components/ui/filter-bar";
import { Field, Input, Select, Textarea } from "@/components/ui/form-controls";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tabs,
  TabsList,
  TabsTrigger,
} from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { Can, useCan } from "@/lib/auth";
import { clean, useUrlState } from "@/lib/hooks";
import { humanize, qty } from "@/lib/utils";

type Product = Schemas["ProductRead"];
type Category = Schemas["ProductCategoryRead"];
type DosageForm = Schemas["DosageFormEnum"];
const ZONES: Schemas["TemperatureZoneEnum"][] = [
  "AMBIENT_15_25C",
  "REFRIGERATED_2_8C",
  "FROZEN_MINUS_20C",
  "ULTRA_LOW_MINUS_80C",
  "CRYO_LN2",
];
const ZONE_RANGE: Record<string, [number, number]> = {
  AMBIENT_15_25C: [15, 25],
  REFRIGERATED_2_8C: [2, 8],
  FROZEN_MINUS_20C: [-25, -15],
  ULTRA_LOW_MINUS_80C: [-90, -60],
  CRYO_LN2: [-196, -150],
};
const FORMS: DosageForm[] = ["VIAL", "TABLET", "CAPSULE", "AMPOULE", "SUSPENSION", "SOLUTION", "POWDER", "PREFILLED_SYRINGE"];
const DEFAULTS = { tab: "products", page: "1", search: "", status: "ACTIVE", category_id: "", storage_type: "" };

function useCategories(includeInactive = false) {
  return useQuery({
    queryKey: ["categories", includeInactive],
    queryFn: () => unwrap(api.GET("/api/v1/product-categories", { params: { query: { include_inactive: includeInactive } } })),
    staleTime: 60_000,
  });
}

const BLANK = {
  sku: "",
  name: "",
  generic_name: "",
  brand_name: "",
  manufacturer: "",
  strength: "",
  description: "",
  unit_of_measure: "vial",
  dosage_form: "VIAL" as DosageForm,
  storage_type: "REFRIGERATED_2_8C",
  min_temperature: "2",
  max_temperature: "8",
  requires_temperature_monitoring: true,
  requires_batch_tracking: true,
  requires_expiry_tracking: true,
  reorder_level: "0",
  maximum_stock_level: "",
  category_id: "",
};

function ProductForm({ product, open, onOpenChange }: { product: Product | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const categories = useCategories();
  const [form, setForm] = useState(BLANK);
  useEffect(() => {
    if (!open) return;
    setForm(
      product
        ? {
            sku: product.sku,
            name: product.name,
            generic_name: product.generic_name ?? "",
            brand_name: product.brand_name ?? "",
            manufacturer: product.manufacturer ?? "",
            strength: product.strength ?? "",
            description: product.description ?? "",
            unit_of_measure: product.unit_of_measure,
            dosage_form: product.dosage_form,
            storage_type: product.storage_type,
            min_temperature: String(Number(product.min_temperature)),
            max_temperature: String(Number(product.max_temperature)),
            requires_temperature_monitoring: product.requires_temperature_monitoring,
            requires_batch_tracking: product.requires_batch_tracking,
            requires_expiry_tracking: product.requires_expiry_tracking,
            reorder_level: String(Number(product.reorder_level)),
            maximum_stock_level: product.maximum_stock_level ? String(Number(product.maximum_stock_level)) : "",
            category_id: product.category_id ?? "",
          }
        : BLANK,
    );
  }, [open, product]);

  const save = useMutation({
    mutationFn: () => {
      const body = {
        ...form,
        generic_name: form.generic_name || null,
        brand_name: form.brand_name || null,
        manufacturer: form.manufacturer || null,
        strength: form.strength || null,
        description: form.description || null,
        maximum_stock_level: form.maximum_stock_level || null,
        category_id: form.category_id || null,
      };
      if (product) {
        // SKU and dosage form are identity fields and cannot change after creation.
        const { sku: _sku, dosage_form: _form, ...update } = body;
        return unwrap(api.PATCH("/api/v1/products/{product_id}", { params: { path: { product_id: product.id } }, body: update }));
      }
      return unwrap(api.POST("/api/v1/products", { body }));
    },
    onSuccess: () => {
      toast.success(product ? "Product updated" : "Product created");
      void qc.invalidateQueries({ queryKey: ["products"] });
      void qc.invalidateQueries({ queryKey: ["lookup", "products"] });
      onOpenChange(false);
    },
  });

  const text = (k: keyof typeof BLANK) => ({
    id: `p-${k}`,
    value: form[k] as string,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setForm({ ...form, [k]: e.target.value }),
  });
  const check = (k: "requires_temperature_monitoring" | "requires_batch_tracking" | "requires_expiry_tracking", label: string) => (
    <label className="flex items-center gap-2 text-sm">
      <input
        type="checkbox"
        className="size-4 accent-[var(--primary)]"
        checked={form[k]}
        onChange={(e) => setForm({ ...form, [k]: e.target.checked })}
      />
      {label}
    </label>
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>{product ? `Edit ${product.sku}` : "New product"}</DialogTitle>
            <DialogDescription>Storage requirements drive put-away validation, transfer checks and cold-chain alerts.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="SKU" htmlFor="p-sku">
              <Input {...text("sku")} required disabled={!!product} />
            </Field>
            <Field label="Name" htmlFor="p-name" className="sm:col-span-2">
              <Input {...text("name")} required />
            </Field>
            <Field label="Generic name (INN)" htmlFor="p-generic_name">
              <Input {...text("generic_name")} />
            </Field>
            <Field label="Brand name" htmlFor="p-brand_name">
              <Input {...text("brand_name")} />
            </Field>
            <Field label="Manufacturer" htmlFor="p-manufacturer">
              <Input {...text("manufacturer")} />
            </Field>
            <Field required label="Dosage form" htmlFor="p-dosage_form">
              <Select {...text("dosage_form")} disabled={!!product}>
                {FORMS.map((d) => (
                  <option key={d} value={d}>
                    {humanize(d)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Strength" htmlFor="p-strength">
              <Input {...text("strength")} placeholder="e.g. 100 mg/mL" />
            </Field>
            <Field label="Unit of measure" htmlFor="p-unit_of_measure">
              <Input {...text("unit_of_measure")} required />
            </Field>
            <Field label="Category" htmlFor="p-category_id">
              <Select {...text("category_id")}>
                <option value="">Uncategorised</option>
                {categories.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field required label="Storage condition" htmlFor="p-storage_type">
              <Select
                id="p-storage_type"
                value={form.storage_type}
                onChange={(e) => {
                  const [min, max] = ZONE_RANGE[e.target.value] ?? [Number(form.min_temperature), Number(form.max_temperature)];
                  setForm({ ...form, storage_type: e.target.value, min_temperature: String(min), max_temperature: String(max) });
                }}
              >
                {ZONES.map((z) => (
                  <option key={z} value={z}>
                    {humanize(z)}
                  </option>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Min °C" htmlFor="p-min_temperature">
                <Input type="number" step="0.1" {...text("min_temperature")} required />
              </Field>
              <Field label="Max °C" htmlFor="p-max_temperature">
                <Input type="number" step="0.1" {...text("max_temperature")} required />
              </Field>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Reorder level" htmlFor="p-reorder_level">
                <Input type="number" min="0" step="any" {...text("reorder_level")} required />
              </Field>
              <Field label="Max stock" htmlFor="p-maximum_stock_level">
                <Input type="number" min="0" step="any" {...text("maximum_stock_level")} />
              </Field>
            </div>
            <Field label="Description" htmlFor="p-description" className="sm:col-span-3">
              <Textarea {...text("description")} />
            </Field>
            <div className="flex flex-wrap gap-4 sm:col-span-3">
              {check("requires_temperature_monitoring", "Temperature monitoring")}
              {check("requires_batch_tracking", "Batch tracking")}
              {check("requires_expiry_tracking", "Expiry tracking")}
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              {product ? "Save" : "Create product"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ProductsTab({
  f,
  set,
  isFiltered,
  reset,
}: {
  f: typeof DEFAULTS;
  set: (p: Partial<typeof DEFAULTS>) => void;
  isFiltered: boolean;
  reset: () => void;
}) {
  const qc = useQueryClient();
  const categories = useCategories(true);
  const canManage = useCan("product.manage");
  const [form, setForm] = useState<{ open: boolean; product: Product | null }>({ open: false, product: null });
  const [deactivating, setDeactivating] = useState<Product | null>(null);
  const [deleting, setDeleting] = useState<DeleteTarget[] | null>(null);
  const list = useQuery({
    queryKey: ["products", f.search, f.status, f.category_id, f.storage_type, f.page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/products", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              search: f.search,
              status: f.status,
              category_id: f.category_id,
              storage_type: f.storage_type,
              sort_by: "sku",
              sort_order: "asc" as const,
            }),
          },
        }),
      ),
  });
  const sel = useSelection(list.data?.items.map((p) => p.id) ?? []);
  const target = (p: Product): DeleteTarget => ({ id: p.id, label: `${p.name} (${p.sku})` });
  const catName = (id: string | null | undefined) => (id ? (categories.data?.find((c) => c.id === id)?.name ?? "-") : "-");
  const reactivate = useMutation({
    mutationFn: (p: Product) => unwrap(api.POST("/api/v1/products/{product_id}/reactivate", { params: { path: { product_id: p.id } } })),
    onSuccess: (p) => {
      toast.success(`${p.name} is active again`);
      void qc.invalidateQueries({ queryKey: ["products"] });
    },
  });

  return (
    <>
      <div className="flex flex-wrap items-start gap-2 px-5 pb-3">
        <FilterBar isFiltered={isFiltered} onClear={reset} className="flex-1">
          <SearchInput placeholder="Search SKU, name, generic or brand…" value={f.search} onSearch={(v) => set({ search: v })} />
          <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="ACTIVE">Active products</option>
            <option value="INACTIVE">Inactive products</option>
            <option value="ALL">All products</option>
          </FilterSelect>
          <FilterSelect aria-label="Category" value={f.category_id} onChange={(e) => set({ category_id: e.target.value })}>
            <option value="">All categories</option>
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect aria-label="Storage" value={f.storage_type} onChange={(e) => set({ storage_type: e.target.value })}>
            <option value="">Any storage condition</option>
            {ZONES.map((z) => (
              <option key={z} value={z}>
                {humanize(z)}
              </option>
            ))}
          </FilterSelect>
        </FilterBar>
        {canManage && (
          <Button onClick={() => setForm({ open: true, product: null })}>
            <Plus /> New product
          </Button>
        )}
      </div>
      {list.isLoading ? (
        <TableSkeleton />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : !list.data?.items.length ? (
        <EmptyState title="No products" />
      ) : (
        <>
          {canManage && (
            <SelectionBar
              count={sel.selected.length}
              noun={sel.selected.length === 1 ? "product" : "products"}
              onClear={sel.clear}
              onDelete={() => setDeleting(list.data!.items.filter((p) => sel.has(p.id)).map(target))}
            />
          )}
          <Table>
            <THead>
              <TR>
                {canManage && (
                  <TH className="w-10">
                    <SelectCheckbox
                      checked={sel.all}
                      indeterminate={sel.some}
                      onChange={sel.toggleAll}
                      label="Select all products on this page"
                    />
                  </TH>
                )}
                <TH>SKU</TH>
                <TH>Product</TH>
                <TH>Form</TH>
                <TH>Category</TH>
                <TH>Storage</TH>
                <TH className="text-right">Reorder at</TH>
                <TH>Status</TH>
                <TH />
              </TR>
            </THead>
            <TBody>
              {list.data.items.map((p) => (
                <TR key={p.id} className={sel.has(p.id) ? "bg-primary/5" : undefined}>
                  {canManage && (
                    <TD>
                      <SelectCheckbox checked={sel.has(p.id)} onChange={() => sel.toggle(p.id)} label={`Select ${p.name}`} />
                    </TD>
                  )}
                  <TD className="whitespace-nowrap font-mono text-xs">{p.sku}</TD>
                  <TD>
                    <span className="font-medium">{p.name}</span>
                    <span className="block text-xs text-muted-foreground">
                      {[p.generic_name, p.strength, p.manufacturer].filter(Boolean).join(" · ")}
                    </span>
                  </TD>
                  <TD className="text-sm">{humanize(p.dosage_form)}</TD>
                  <TD className="text-sm">{catName(p.category_id)}</TD>
                  <TD className="whitespace-nowrap text-sm">
                    {p.requires_temperature_monitoring && <Snowflake className="mr-1 inline size-3.5 text-info" aria-label="Cold chain" />}
                    {qty(p.min_temperature, 0)} to {qty(p.max_temperature, 0)} °C
                  </TD>
                  <TD className="text-right tabular">
                    {qty(p.reorder_level, 0)} {p.unit_of_measure}
                  </TD>
                  <TD>
                    <StatusBadge status={p.status} />
                  </TD>
                  <TD className="whitespace-nowrap text-right">
                    {canManage && (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon" aria-label={`Actions for ${p.name}`}>
                            <MoreHorizontal />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => setForm({ open: true, product: p })}>Edit</DropdownMenuItem>
                          {p.status === "ACTIVE" ? (
                            <DropdownMenuItem onSelect={() => setDeactivating(p)}>Deactivate</DropdownMenuItem>
                          ) : (
                            <DropdownMenuItem disabled={reactivate.isPending} onSelect={() => reactivate.mutate(p)}>
                              Reactivate
                            </DropdownMenuItem>
                          )}
                          <DropdownMenuSeparator />
                          <DropdownMenuItem className="text-destructive" onSelect={() => setDeleting([target(p)])}>
                            Delete…
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    )}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <Pagination
            page={list.data.page}
            limit={list.data.limit}
            totalPages={list.data.total_pages}
            total={list.data.total}
            onPage={(p) => set({ page: String(p) })}
          />
        </>
      )}
      <DeleteDialog
        targets={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        path="/api/v1/products/delete"
        noun={{ one: "product", many: "products" }}
        invalidate={[["products"]]}
        onDeleted={sel.clear}
      />
      <ProductForm product={form.product} open={form.open} onOpenChange={(o) => setForm((s) => ({ ...s, open: o }))} />
      <ReasonDialog
        open={!!deactivating}
        onOpenChange={(o) => !o && setDeactivating(null)}
        title={`Deactivate ${deactivating?.sku ?? ""}`}
        description="Blocked while stock is on hand. History is kept; the product can no longer be ordered."
        optional
        destructive
        confirmLabel="Deactivate"
        onConfirm={async () => {
          await unwrap(api.DELETE("/api/v1/products/{product_id}", { params: { path: { product_id: deactivating!.id } } }));
          toast.success("Product deactivated");
          void qc.invalidateQueries({ queryKey: ["products"] });
        }}
      />
    </>
  );
}

function CategoriesTab() {
  const qc = useQueryClient();
  const categories = useCategories(true);
  const [editing, setEditing] = useState<Category | "new" | null>(null);
  const [deleting, setDeleting] = useState<DeleteTarget[] | null>(null);
  const canManageCategories = useCan("product.manage");
  const csel = useSelection(categories.data?.map((c) => c.id) ?? []);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  useEffect(() => {
    if (editing && editing !== "new") {
      setName(editing.name);
      setDescription(editing.description ?? "");
    } else {
      setName("");
      setDescription("");
    }
  }, [editing]);
  const refresh = () => void qc.invalidateQueries({ queryKey: ["categories"] });
  const save = useMutation({
    mutationFn: () =>
      editing && editing !== "new"
        ? unwrap(
            api.PATCH("/api/v1/product-categories/{category_id}", {
              params: { path: { category_id: editing.id } },
              body: { name, description: description || null },
            }),
          )
        : unwrap(api.POST("/api/v1/product-categories", { body: { name, description: description || null } })),
    onSuccess: () => {
      toast.success("Category saved");
      setEditing(null);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (c: Category) =>
      unwrap(api.DELETE("/api/v1/product-categories/{category_id}", { params: { path: { category_id: c.id } } })),
    onSuccess: () => {
      toast.success("Category deactivated");
      refresh();
    },
  });
  const reactivate = useMutation({
    mutationFn: (c: Category) =>
      unwrap(api.POST("/api/v1/product-categories/{category_id}/reactivate", { params: { path: { category_id: c.id } } })),
    onSuccess: (c) => {
      toast.success(`${c.name} is active again`);
      refresh();
    },
  });

  return (
    <>
      <Can perm="product.manage">
        <div className="flex justify-end px-5 pb-3">
          <Button size="sm" onClick={() => setEditing("new")}>
            <Plus /> New category
          </Button>
        </div>
      </Can>
      {categories.isLoading ? (
        <TableSkeleton rows={4} />
      ) : !categories.data?.length ? (
        <EmptyState title="No categories" />
      ) : (
        <>
          {canManageCategories && (
            <SelectionBar
              count={csel.selected.length}
              noun={csel.selected.length === 1 ? "category" : "categories"}
              onClear={csel.clear}
              onDelete={() => setDeleting(categories.data!.filter((c) => csel.has(c.id)).map((c) => ({ id: c.id, label: c.name })))}
            />
          )}
          <Table>
            <THead>
              <TR>
                {canManageCategories && (
                  <TH className="w-10">
                    <SelectCheckbox checked={csel.all} indeterminate={csel.some} onChange={csel.toggleAll} label="Select all categories" />
                  </TH>
                )}
                <TH>Name</TH>
                <TH>Description</TH>
                <TH>Status</TH>
                <TH />
              </TR>
            </THead>
            <TBody>
              {categories.data.map((c) => (
                <TR key={c.id} className={csel.has(c.id) ? "bg-primary/5" : undefined}>
                  {canManageCategories && (
                    <TD>
                      <SelectCheckbox checked={csel.has(c.id)} onChange={() => csel.toggle(c.id)} label={`Select ${c.name}`} />
                    </TD>
                  )}
                  <TD className="font-medium">{c.name}</TD>
                  <TD className="text-sm text-muted-foreground">{c.description ?? "-"}</TD>
                  <TD>{c.status === "ACTIVE" ? <Badge tone="success">Active</Badge> : <Badge>Inactive</Badge>}</TD>
                  <TD className="text-right">
                    <Can perm="product.manage">
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon" aria-label={`Actions for ${c.name}`}>
                            <MoreHorizontal />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => setEditing(c)}>Edit</DropdownMenuItem>
                          {c.status === "ACTIVE" ? (
                            <DropdownMenuItem onSelect={() => remove.mutate(c)}>Deactivate</DropdownMenuItem>
                          ) : (
                            <DropdownMenuItem disabled={reactivate.isPending} onSelect={() => reactivate.mutate(c)}>
                              Reactivate
                            </DropdownMenuItem>
                          )}
                          <DropdownMenuSeparator />
                          <DropdownMenuItem className="text-destructive" onSelect={() => setDeleting([{ id: c.id, label: c.name }])}>
                            Delete…
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </Can>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </>
      )}
      <DeleteDialog
        targets={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        path="/api/v1/product-categories/delete"
        noun={{ one: "category", many: "categories" }}
        invalidate={[["categories"]]}
        onDeleted={csel.clear}
      />
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <DialogHeader>
              <DialogTitle>{editing === "new" ? "New category" : "Edit category"}</DialogTitle>
            </DialogHeader>
            <Field label="Name" htmlFor="c-name">
              <Input id="c-name" value={name} onChange={(e) => setName(e.target.value)} required />
            </Field>
            <Field label="Description" htmlFor="c-desc">
              <Textarea id="c-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
            </Field>
            <DialogFooter>
              <Button type="submit" loading={save.isPending}>
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

function ProductsView() {
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  return (
    <>
      <PageHeader title="Products" description="The products you stock, with their identifiers, dosage forms and storage requirements." />
      <Card>
        <CardHeader>
          <Tabs value={f.tab} onValueChange={(v) => set({ tab: v })}>
            <TabsList>
              <TabsTrigger value="products">Products</TabsTrigger>
              <TabsTrigger value="categories">Categories</TabsTrigger>
            </TabsList>
          </Tabs>
        </CardHeader>
        <CardContent className="p-0">
          {f.tab === "products" ? <ProductsTab f={f} set={set} isFiltered={isFiltered} reset={reset} /> : <CategoriesTab />}
        </CardContent>
      </Card>
    </>
  );
}

export default function ProductsPage() {
  return (
    <Suspense>
      <ProductsView />
    </Suspense>
  );
}
