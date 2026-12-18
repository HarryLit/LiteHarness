import { test, expect } from "@playwright/test";

test("会话累计跨轮次保存，未知缓存计入分母，弹窗实时更新", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  for (const message of ["累计第一轮", "累计第二轮"]) {
    await input.fill(message);
    await page.getByRole("button", { name: "发送消息", exact: true }).click();
    await expect(page.getByText(`已收到，${message}`, { exact: true })).toBeVisible();
  }
  await page.getByRole("button", { name: "上下文管理", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("summary").filter({ hasText: "统计与设置说明" }).click();
  const counts = dialog.locator('dt:text-is("API 请求 / 图片") + dd');
  await expect(counts).toHaveText("2 / 0");
  await dialog.locator("summary").filter({ hasText: /^请求明细/ }).click();
  const summary = dialog.getByLabel("会话累计用量", { exact: true });
  await expect(summary).toContainText("2 次");
  await expect(dialog.locator(".context-cache-summary")).toContainText("64.0%");
  const cachedSummary = { request_count: 3, input_tokens: 3000, output_tokens: 150,
    cached_tokens: 1280, uncached_tokens: 1720, cache_hit_rate: 1280 / 3000,
    cache_unknown_requests: 1, input_unknown_requests: 0, output_unknown_requests: 0,
    pending_requests: 0, historical_incomplete: false };
  await page.route("**/api/threads/*/usage", (route) => route.fulfill({ json: cachedSummary }));
  await expect(dialog.locator(".context-cache-summary")).toContainText("42.7%");
  await expect(summary).toContainText("3 次");
  await expect(counts).toHaveText("3 / 0");
  await expect(summary).toContainText("平均输入 / 次0.977K tok");
  await expect(summary).toContainText("平均输出 / 次0.049K tok");
  await page.unroute("**/api/threads/*/usage");
  await page.reload();
  await page.getByRole("button", { name: "上下文管理", exact: true }).click();
  await dialog.locator("summary").filter({ hasText: /^请求明细/ }).click();
  await expect(summary).toContainText("2 次");
  await expect(dialog.locator(".context-cache-summary")).toContainText("64.0%");
});
