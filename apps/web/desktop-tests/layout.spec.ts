import { expect, test } from "@playwright/test";

for (const height of [900, 650]) {
  test(`浏览器模拟 Desktop 时输入区保持在 ${height}px 视口内`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height });
    await page.goto("/");
    const model = page.getByRole("button", { name: "切换模型" });
    await expect(model).toBeVisible();
    await expect(page.locator(".desktop-titlebar-space")).toHaveCount(0);
    const shell = await page.locator(".app-shell").boundingBox();
    const button = await model.boundingBox();
    expect(shell?.y).toBe(0);
    expect(button!.y + button!.height).toBeLessThanOrEqual(height);
  });
}

test("Desktop 原生标题栏占位不会将输入区挤出视口", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  const model = page.getByRole("button", { name: "切换模型" });
  await expect(model).toBeVisible();
  await page.evaluate(() => {
    const titlebar = document.createElement("div");
    titlebar.className = "desktop-titlebar-space";
    document.querySelector("#root")!.prepend(titlebar);
  });
  const shell = await page.locator(".app-shell").boundingBox();
  const button = await model.boundingBox();
  expect(shell?.y).toBe(36);
  expect(button!.y + button!.height).toBeLessThanOrEqual(900);
});
