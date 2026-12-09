import { test, expect } from "@playwright/test";

test.afterEach(async ({ request }) => {
  await request.put("/api/memory/settings", { data: { enabled: true } });
});

test("一个开关同时开启两种保存路径，关闭后保留记录", async ({ page, request }, testInfo) => {
  await request.put("/api/memory/settings", { data: { enabled: false } });
  await page.goto("/#/settings");
  const toggle = page.getByRole("switch", { name: "启用长期记忆" });
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  await expect(page.getByRole("combobox", { name: "记忆收集模式" })).toHaveCount(0);
  await page.getByRole("button", { name: "返回", exact: true }).click();
  await page.getByRole("textbox", { name: "消息", exact: true }).fill("请记住：代码示例优先用 Python。");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(page.getByText("已收到，请记住：代码示例优先用 Python。", { exact: true })).toBeVisible();
  await expect.poll(async () => (await request.get("/api/memories")).json().then((rows) => rows.some((r: { source_type: string; key: string }) => r.source_type === "explicit" && r.key === "example_language"))).toBe(true);
  await page.getByRole("textbox", { name: "消息", exact: true }).fill("我平时习惯使用 PostgreSQL 数据库。");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(page.getByText("已收到，我平时习惯使用 PostgreSQL 数据库。", { exact: true })).toBeVisible();
  await expect.poll(async () => (await request.get("/api/memories")).json().then((rows) => rows.some((r: { content: string }) => r.content.includes("习惯使用 PostgreSQL")))).toBe(true);
  await page.getByRole("button", { name: "设置", exact: true }).click();
  await page.getByRole("combobox", { name: "记忆范围" }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("全局记忆", { exact: true }).click();
  const row = page.locator(".settings-memory-list > li").filter({ hasText: "习惯使用 PostgreSQL" });
  await expect(row.getByText("长期事实", { exact: true })).toBeVisible();
  await expect(row.getByText("自动收集", { exact: true })).toBeVisible();
  await expect(row.getByText("自动核心记忆", { exact: true })).toHaveCount(0);
  await row.getByRole("button", { name: "设为核心记忆" }).click();
  await expect(row.getByText("已置顶", { exact: true })).toBeVisible();
  await row.getByRole("button", { name: "移出核心记忆" }).click();
  await expect(row.getByRole("button", { name: "设为核心记忆" })).toBeVisible();
  await row.getByText("查看来源（1）", { exact: true }).click();
  await expect(row.getByText("原话：习惯使用 PostgreSQL 数据库", { exact: true })).toBeVisible();
  await page.getByRole("switch", { name: "启用长期记忆" }).click();
  await expect(page.getByRole("switch", { name: "启用长期记忆" })).toHaveAttribute("aria-checked", "false");
  await expect(row).toBeVisible();
  await page.reload();
  await expect(page.getByRole("switch", { name: "启用长期记忆" })).toHaveAttribute("aria-checked", "false");
  await page.getByRole("combobox", { name: "记忆范围" }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("全局记忆", { exact: true }).click();
  await expect(page.getByText("习惯使用 PostgreSQL 数据库", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({ path: testInfo.outputPath("memory-collection-mobile.png"), fullPage: true });
});
