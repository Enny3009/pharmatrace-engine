import { toast } from "sonner";

import { ApiError } from "@/lib/api/client";

/**
 * Turns any failure into words a user can act on.
 *
 * Backend business-rule messages are already written for people ("Location still holds stock;
 * move it first."), so they are shown as they are. Error codes and request ids are for support,
 * not for users: they are only shown (as a short reference) when the server itself failed.
 */
export interface FriendlyError {
  title: string;
  description?: string;
}

/** Display names for API field names that do not read well when simply de-snake-cased. */
const FIELD_LABELS: Record<string, string> = {
  sku: "SKU",
  min_temperature: "Minimum temperature",
  max_temperature: "Maximum temperature",
  reorder_level: "Reorder level",
  maximum_stock_level: "Maximum stock level",
  unit_of_measure: "Unit of measure",
  ordered_quantity: "Ordered quantity",
  unit_cost: "Unit cost",
  po_number: "PO number",
  supplier_code: "Supplier code",
  admin_email: "Email",
  admin_password: "Password",
  admin_first_name: "First name",
  admin_last_name: "Last name",
  license_number: "Licence number",
  reauth_password: "Password",
  expiry_date: "Expiry date",
  manufacturing_date: "Manufacturing date",
  lot_number: "Lot number",
  batch_number: "Batch number",
};

export function fieldLabel(field: string): string {
  const name = field.split(".").pop() ?? field;
  const known = FIELD_LABELS[name];
  if (known) return known;
  const words = name.replace(/_id$/, "").replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Rewrites Pydantic's validation messages as the end of a sentence about the field. */
export function friendlyValidationMessage(message: string): string {
  const rules: [RegExp, (m: RegExpMatchArray) => string][] = [
    [/^Value error, (.*)$/s, (m) => m[1] ?? ""],
    [/^Field required$/, () => "is required"],
    [/^String should have at most (\d+) characters?$/, (m) => `must be at most ${m[1]} characters`],
    [/^String should have at least (\d+) characters?$/, (m) => `must be at least ${m[1]} characters`],
    [/^List should have at least (\d+) items?/, (m) => `needs at least ${m[1]} ${m[1] === "1" ? "entry" : "entries"}`],
    [/^value is not a valid email address/i, () => "must be a valid email address"],
    [/^Input should be a valid email/i, () => "must be a valid email address"],
    [/^Input should be greater than or equal to (.+)$/, (m) => `must be ${m[1]} or more`],
    [/^Input should be greater than (.+)$/, (m) => `must be more than ${m[1]}`],
    [/^Input should be less than or equal to (.+)$/, (m) => `must be ${m[1]} or less`],
    [/^Input should be less than (.+)$/, (m) => `must be less than ${m[1]}`],
    [/^Input should be a valid (number|decimal|integer)/, () => "must be a number"],
    [/^Input should be a valid UUID/, () => "must be selected"],
    [/^Input should be a valid date/, () => "must be a valid date"],
    [/^Input should be /, () => "has a value that is not allowed"],
    [/^String should match pattern/, () => "has an invalid format"],
  ];
  for (const [pattern, render] of rules) {
    const m = message.match(pattern);
    if (m) return render(m);
  }
  return message.charAt(0).toLowerCase() + message.slice(1);
}

interface ValidationIssue {
  field: string;
  message: string;
}

/** One readable sentence per invalid field, e.g. "Country must be at most 2 characters". */
export function validationSentences(error: ApiError): string[] {
  const issues = (error.details?.errors as ValidationIssue[] | undefined) ?? [];
  return issues.map(({ field, message }) => {
    const text = friendlyValidationMessage(message);
    // Model-level rules (field "body") already read as a full sentence.
    const segments = field.split(".").filter((p) => p !== "body" && p !== "query" && !/^\d+$/.test(p));
    if (!segments.length || /^[A-Z]/.test(text)) return text.replace(/\.$/, "");
    return `${fieldLabel(segments.at(-1) ?? field)} ${text}`;
  });
}

const BY_CODE: Record<string, FriendlyError> = {
  CONCURRENCY_CONFLICT: {
    title: "This record was changed by someone else",
    description: "Reload the page to see the latest version, then try again.",
  },
  INTEGRITY_CONSTRAINT_VIOLATION: {
    title: "This conflicts with an existing record",
    description: "Check for a duplicate code or name and try again.",
  },
  RATE_LIMITED: { title: "Too many attempts", description: "Please wait a minute and try again." },
  PERMISSION_DENIED: { title: "You don't have permission to do this", description: "Ask an administrator if you need access." },
  FORBIDDEN: { title: "You don't have permission to do this", description: "Ask an administrator if you need access." },
};

/** The same message as one line, for inline alerts inside forms. */
export function errorText(error: unknown): string {
  const { title, description } = describeError(error);
  return description ? `${title}. ${description}` : `${title}.`;
}

/** Shows a failure as a toast (for actions outside react-query mutations). */
export function toastError(error: unknown): void {
  const { title, description } = describeError(error);
  toast.error(title, { description, duration: 7000 });
}

export function describeError(error: unknown): FriendlyError {
  if (!(error instanceof ApiError)) {
    return { title: "Can't reach the server", description: "Check your connection and try again." };
  }
  if (error.code === "VALIDATION_ERROR") {
    const sentences = validationSentences(error);
    if (sentences.length <= 1) return { title: sentences[0] ?? "Please check the details you entered" };
    return {
      title: "Please correct the highlighted details",
      description: sentences.slice(0, 3).join(". ") + (sentences.length > 3 ? "…" : ""),
    };
  }
  const known = BY_CODE[error.code];
  if (known) return known;
  if (error.status >= 500 || error.code === "UNKNOWN_ERROR") {
    return {
      title: "Something went wrong on our side",
      description: `Please try again.${error.requestId ? ` If it keeps happening, quote reference ${error.requestId.slice(0, 8).toUpperCase()}.` : ""}`,
    };
  }
  if (error.status === 403 && !error.message) {
    return { title: "You don't have permission to do this", description: "Ask an administrator if you need access." };
  }
  return { title: error.message.replace(/\.$/, "") };
}
