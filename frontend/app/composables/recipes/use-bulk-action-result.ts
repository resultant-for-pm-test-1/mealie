import type { BulkActionResult } from "~/lib/api/types/recipe";

export type BulkActionSummaryColor = "success" | "warning" | "error";

export interface BulkActionSummary {
  color: BulkActionSummaryColor;
  message: string;
  failed: string[];
}

type Translate = (key: string, params?: Record<string, unknown>) => string;

/**
 * Turns the result of a bulk tag, categorize or settings action into what the
 * Data Management > Recipes page shows: how many recipes were updated and which failed.
 */
export function summarizeBulkActionResult(result: BulkActionResult, t: Translate): BulkActionSummary {
  const updated = result.updated ?? 0;
  const failed = (result.failed ?? []).map(recipe => recipe.name || recipe.slug);

  if (updated === 0) {
    return { color: "error", message: t("data-pages.recipes.bulk-result-none-updated"), failed };
  }

  if (failed.length > 0) {
    return {
      color: "warning",
      message: t("data-pages.recipes.bulk-result-partially-updated", { count: updated, failed: failed.length }),
      failed,
    };
  }

  return { color: "success", message: t("data-pages.recipes.bulk-result-updated", { count: updated }), failed };
}
