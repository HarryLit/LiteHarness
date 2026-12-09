import { test, expect } from "@playwright/test";

test("任务清单随真实工具更新、刷新恢复并按轮次保留", async ({ page }, testInfo) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await expect(input).toBeEnabled();
  await input.fill("任务进度验证");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  const progress = page.getByRole("region", { name: "任务进度" });
  await expect(progress).toContainText("2 / 2 已完成");
  await expect(progress).toContainText("查阅资料");
  await page.reload();
  await expect(progress).toContainText("2 / 2 已完成");
  await input.fill("普通问候");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(page.getByText("已收到，普通问候", { exact: true })).toBeVisible();
  await expect(progress).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath("task-progress-desktop.png") });
});

test("手机实时计划停止后标明未完成，刷新保持终态", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await expect(input).toBeEnabled();
  await input.fill("任务进度停止验证");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  const progress = page.getByRole("region", { name: "任务进度" });
  await expect(progress).toContainText("进行中");
  await page.getByRole("button", { name: "停止任务", exact: true }).click();
  await expect(progress.locator(".task-step.failed")).toHaveCount(2);
  await page.reload();
  await expect(progress.locator(".task-step.failed")).toHaveCount(2);
  await expect(progress).toContainText("任务已停止");
  await page.screenshot({ path: testInfo.outputPath("task-progress-mobile.png") });
});
