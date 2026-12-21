import { expect, test } from "@playwright/test";

test("Desktop 内置模型的默认思考档位只出现一次", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "切换模型" }).click();
  const dialog = page.getByRole("dialog", { name: "选择模型" });
  await expect(dialog).toBeVisible();
  const slider = dialog.getByRole("slider");
  await expect(slider).toHaveAttribute("max", "3");
  await slider.focus();
  await slider.press("Home");
  const labels: string[] = [];
  for (let index = 0; index < 4; index++) {
    labels.push((await slider.getAttribute("aria-valuetext")) ?? "");
    if (index < 3) await slider.press("ArrowRight");
  }
  expect(labels).toEqual(["NONE", "LOW", "HIGH (默认)", "MAX"]);
});

test("自定义模型可以保留不发送推理参数的默认选项", async ({ page }) => {
  await page.route("**/api/models", async route => {
    const response = await route.fetch();
    const catalog = await response.json();
    const model = catalog.providers[0].models.find((item: { id: string }) => item.id === catalog.default.model);
    model.thinking = ["low", "high"];
    model.thinking_default = "auto";
    catalog.default.thinking = "auto";
    await route.fulfill({ response, json: catalog });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "切换模型" }).click();
  const slider = page.getByRole("dialog", { name: "选择模型" }).getByRole("slider");
  await expect(slider).toHaveAttribute("max", "2");
  await slider.focus();
  await slider.press("Home");
  await expect(slider).toHaveAttribute("aria-valuetext", "无推理设置");
  await slider.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuetext", "LOW");
  await slider.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuetext", "HIGH");
});
