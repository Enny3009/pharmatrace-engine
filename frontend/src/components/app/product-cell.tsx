/** A product as shown in tables: the name first, the SKU underneath in small type. */
export function ProductCell({ name, sku, children }: { name: string; sku: string; children?: React.ReactNode }) {
  return (
    <div className="min-w-40 max-w-60">
      <span className="line-clamp-2 font-medium" title={name}>
        {name}
      </span>
      <span className="block font-mono text-xs text-muted-foreground">{sku}</span>
      {children}
    </div>
  );
}
