import { describe, test, expect } from "vitest";
import { i18n } from "~/tests/setup";

type Summarize = typeof import("../use-bulk-action-result").summarizeBulkActionResult;

// The helper is loaded inside each test so that, before it exists, the tests run and fail on their assertions.
const helperModules = import.meta.glob<{ summarizeBulkActionResult?: Summarize }>("../use-bulk-action-result.ts");

async function loadSummarize(): Promise<Summarize> {
  const load = Object.values(helperModules)[0];
  const mod = load ? await load() : undefined;
  expect(mod?.summarizeBulkActionResult, "summarizeBulkActionResult is not available").toBeTypeOf("function");
  return mod!.summarizeBulkActionResult!;
}

const t = (key: string, params?: Record<string, unknown>) => i18n.global.t(key, params ?? {});

function recipe(name: string) {
  return { slug: name.toLowerCase().replace(/\s+/g, "-"), name };
}

describe("summarizeBulkActionResult", () => {
  // TD-8
  test("shows how many recipes were updated", async () => {
    const summarize = await loadSummarize();

    const summary = summarize({ updated: 3, failed: [] }, t);

    expect(summary.color).toBe("success");
    expect(summary.message).toContain("3");
    expect(summary.failed).toEqual([]);
  });

  // TD-9
  test("lists each recipe that failed", async () => {
    const summarize = await loadSummarize();

    const summary = summarize({ updated: 1, failed: [recipe("Apple Pie"), recipe("Banana Bread")] }, t);

    expect(summary.color).toBe("warning");
    expect(summary.message).toContain("1");
    expect(summary.failed).toEqual(["Apple Pie", "Banana Bread"]);
  });

  // TD-10
  test("shows zero recipes updated instead of a success message when every recipe fails", async () => {
    const summarize = await loadSummarize();
    const failed = [recipe("Apple Pie"), recipe("Banana Bread"), recipe("Carrot Cake")];

    const summary = summarize({ updated: 0, failed }, t);
    const success = summarize({ updated: 3, failed: [] }, t);

    expect(summary.color).toBe("error");
    expect(summary.message).toContain("0");
    expect(summary.message).not.toBe(t("data-pages.recipes.bulk-result-updated", { count: 0 }));
    expect(summary.message).not.toBe(success.message.replace("3", "0"));
    expect(summary.failed).toEqual(["Apple Pie", "Banana Bread", "Carrot Cake"]);
  });
});
