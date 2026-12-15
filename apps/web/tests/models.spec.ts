import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

async function openPicker(page: import("@playwright/test").Page) {
  await page.getByRole("button", { name: "切换模型" }).click();
  await expect(page.getByRole("dialog", { name: "选择模型" })).toBeVisible();
  const model = page.getByRole("button", {
    name: /DeepSeek|OpenAI|阿里云百炼/,
  });
  await expect(model).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("combobox", { name: "提供商" })).toHaveCount(0);
  await model.click();
}

async function choose(
  page: import("@playwright/test").Page,
  field: string,
  label: string,
) {
  await page.getByRole("combobox", { name: field }).click();
  await page
    .locator(".ant-select-dropdown:visible .ant-select-item-option-content")
    .getByText(label, { exact: true })
    .click();
}
async function selected(
  page: import("@playwright/test").Page,
  field: string,
  label: string,
) {
  await expect(
    page
      .getByRole("combobox", { name: field })
      .locator("xpath=ancestor::*[contains(@class, 'ant-select')][1]"),
  ).toContainText(label);
}
async function setThinking(
  page: import("@playwright/test").Page,
  label: string,
) {
  const slider = page.getByRole("slider");
  await slider.focus();
  await slider.press("Home");
  const maximum = Number(await slider.getAttribute("max"));
  for (let index = 0; index <= maximum; index++) {
    if ((await slider.getAttribute("aria-valuetext"))?.split(" ")[0] === label.toUpperCase()) return;
    await slider.press("ArrowRight");
  }
  throw new Error(`没有找到档位 ${label}`);
}
async function expectThinking(
  page: import("@playwright/test").Page,
  label: string,
) {
  await expect(page.locator(".thinking-current")).toHaveText(label);
}

test("提供商、模型与原生思考档位联动，选择会用于请求并在刷新后恢复", async ({
  page,
}) => {
  await page.goto("/");
  const modelButton = page.getByRole("button", { name: "切换模型" });
  await expect(
    page.getByText("支持图片粘贴与拖拽", { exact: true }),
  ).toHaveCount(0);
  await expect(modelButton.locator(".composer-model-thinking")).toHaveText(
    "HIGH",
  );
  await openPicker(page);
  await selected(page, "提供商", "DeepSeek");
  await expect(page.getByRole("textbox", {name:"搜索模型"})).toHaveCount(0);
  await expect(page.getByRole("slider")).toHaveAttribute("max", "3");
  await expect(page.locator(".discrete-slider-track")).toHaveCSS("height", "26px");
  await expect(page.locator(".discrete-slider-thumb")).toHaveCSS("height", "30px");
  const track = page.locator(".discrete-slider-track");
  const thumb = page.locator(".discrete-slider-thumb");
  await expect(track).toHaveCSS("border-radius", "999px");
  await expect(thumb).toHaveCSS("border-radius", "50%");
  await expect(thumb).toHaveCSS("background-color", "rgb(20, 33, 61)");
  const stops = page.locator(".discrete-slider-stop");
  await expect(stops).toHaveCount(4);
  await expect(stops.first()).toHaveCSS("width", "10px");
  await expect(stops.first()).toHaveCSS("height", "10px");
  await page.getByRole("slider").click({trial:true});
  await page.mouse.move(0, 0);
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().filter(animation =>
      animation.effect?.getComputedTiming().iterations !== Infinity
    ).map(animation => animation.finished.catch(() => {})));
  });
  const sliderBounds = (await page.getByRole("slider").boundingBox())!;
  const thumbBounds = (await thumb.boundingBox())!;
  const trackBounds = (await track.boundingBox())!;
  expect(trackBounds.y - thumbBounds.y).toBeCloseTo(2, 0);
  expect(thumbBounds.y + thumbBounds.height - trackBounds.y - trackBounds.height).toBeCloseTo(2, 0);
  await page.mouse.move(sliderBounds.x + sliderBounds.width * .15, sliderBounds.y + 15);
  await expect(thumb).toHaveCSS("transform", "none");
  const stopBounds = (await stops.nth(1).boundingBox())!;
  await page.mouse.move(stopBounds.x + 5, stopBounds.y + 5);
  await expect(stops.nth(1)).toHaveCSS("transform", "matrix(1.4, 0, 0, 1.4, -5, -5)");
  await expect(thumb).toHaveCSS("transform", "none");
  await page.mouse.move(thumbBounds.x + 15, thumbBounds.y + 15);
  await expect(thumb).toHaveCSS("transform", "matrix(1.13, 0, 0, 1.13, 0, 0)");
  await expect(stops.nth(1)).toHaveCSS("transform", "matrix(1, 0, 0, 1, -5, -5)");
  await page.mouse.down();
  await page.mouse.move(sliderBounds.x + 15 + (sliderBounds.width - 30) * .45, sliderBounds.y + 15, {steps:8});
  const movingValue = Number(await page.getByRole("slider").inputValue());
  expect(movingValue).toBeGreaterThan(1.1);
  expect(movingValue).toBeLessThan(1.6);
  expect(movingValue % 1).not.toBe(0);
  await expectThinking(page, "LOW");
  await expect(page.getByRole("slider")).toHaveAttribute("aria-valuetext", "LOW");
  await page.mouse.up();
  await expect(page.getByRole("slider")).toHaveValue("1");
  await expectThinking(page, "LOW");
  await expect(thumb).toHaveCSS("transition-duration", "0.42s, 0.16s, 0.16s");
  await stops.first().click({force:true});
  await expectThinking(page, "NONE");
  expect(await thumb.evaluate(element => element.getAnimations().some(animation =>
    animation.playState === "running" && (animation.effect as KeyframeEffect).getKeyframes().some(frame => "left" in frame)
  ))).toBe(true);
  await expect(page.locator(".discrete-slider")).not.toHaveClass(/dragging/);
  await expect(thumb).toHaveCSS("transform", "matrix(1.13, 0, 0, 1.13, 0, 0)");
  await expect(thumb).toHaveCSS("left", "0px");
  await page.mouse.move(0, 0);
  await expect(thumb).toHaveCSS("transform", "none");
  await setThinking(page, "max");
  await expectThinking(page, "MAX");
  await choose(page, "提供商", "OpenAI");
  await page.getByRole("radio", { name: /GPT-6.2 Sol/ }).check();
  await expectThinking(page, "MEDIUM (默认)");
  await setThinking(page, "high");
  await expectThinking(page, "HIGH");
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect(modelButton.locator(".composer-model-name")).toHaveText(
    "GPT-6.2 Sol",
  );
  await expect(modelButton.locator(".composer-model-thinking")).toHaveText(
    "HIGH",
  );
  await page.getByRole("textbox", { name: "消息" }).fill("模型选择验证");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(
    page.getByText("已选 openai / gpt-6.2-sol / high", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await page.reload();
  await expect(modelButton).toHaveAccessibleDescription(
    "当前模型 GPT-6.2 Sol，推理设置 HIGH",
  );
  await openPicker(page);
  await selected(page, "提供商", "OpenAI");
  await expect(page.getByRole("radio", { name: /GPT-6.2 Sol/ })).toBeChecked();
  await expectThinking(page, "HIGH");
});

test("千问模型的档位与预算分别展示，非思考模型不提供档位", async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await openPicker(page);
  await choose(page, "提供商", "阿里云百炼");
  await page.getByRole("radio", { name: /Qwen3.8 Max/ }).check();
  await expectThinking(page, "XHIGH (默认)");
  await setThinking(page, "medium");
  await page.getByRole("radio", { name: /Qwen4 Max/ }).check();
  await expectThinking(page, "HIGH (默认)");
  await page.getByRole("radio", { name: /Qwen Plus qwen-plus/ }).check();
  await page.getByRole("button", { name: "改为自定义 Token 数" }).click();
  const budget = page.getByRole("spinbutton", {
    name: "思考过程的最大 Token 数",
  });
  const apply = page.getByRole("button", { name: "应用", exact: true });
  await expect(page.getByRole("slider")).toBeDisabled();
  await budget.fill("");
  await expect(apply).toBeDisabled();
  await budget.fill("81921");
  await expect(apply).toBeDisabled();
  await budget.fill("4096");
  await expect(apply).toBeEnabled();
  const violations = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa"])
    .analyze();
  expect(
    violations.violations.map((item) => ({
      id: item.id,
      nodes: item.nodes.map((node) => node.target),
    })),
  ).toEqual([]);
  const dialog = page.getByRole("dialog", { name: "选择模型" });
  const bounds = (await dialog.boundingBox())!;
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
  await page.screenshot({
    path: testInfo.outputPath("mobile-model-picker.png"),
    fullPage: true,
  });
  await page.getByRole("radio", { name: /Qwen Max qwen-max/ }).check();
  await expect(page.getByRole("slider")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "切换模型" })).toBeFocused();
  await expect(page.locator(".composer-model")).toContainText("DeepSeek Flash");
});

test("未配置密钥的提供商可以浏览，应用按钮提示并禁用", async ({ page }) => {
  await page.route("**/api/models", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.providers.find(
      (item: { id: string }) => item.id === "openai",
    ).available = false;
    await route.fulfill({ json: body });
  });
  await page.goto("/");
  await openPicker(page);
  await choose(page, "提供商", "OpenAI · 未配置密钥");
  await expect(
    page.getByRole("button", { name: "应用", exact: true }),
  ).toBeDisabled();
  await expect(page.getByText(/请在后端配置 OPENAI_API_KEY/)).toBeVisible();
});

test("运行中切换模型只影响下一次发送", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "消息" }).fill("长回复模型切换");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("第 4 段。", { exact: false })).toBeVisible();
  await openPicker(page);
  await expect(page.getByText(/修改从下一条消息生效/)).toBeVisible();
  await choose(page, "提供商", "OpenAI");
  await page.getByRole("radio", { name: /GPT-6.2 Astra/ }).check();
  await setThinking(page, "low");
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect(page.getByText("第 75 段。", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await page.getByRole("textbox", { name: "消息" }).fill("模型选择验证");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(
    page.getByText("已选 openai / gpt-6.2-astra / low", { exact: true }),
  ).toBeVisible();
});

test("文字模型遇到图片时保留草稿并提示更换模型", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "添加图片", exact: true })).toBeEnabled();
  await page.locator("input[type=file]").setInputFiles({
    name: "image.png",
    mimeType: "image/png",
    buffer: Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==",
      "base64",
    ),
  });
  await openPicker(page);
  await page.getByRole("radio", { name: /DeepSeek V4 Pro/ }).check();
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByRole("alert")).toContainText("该模型不支持图片");
  await expect(page.getByAltText("待发送的图片")).toBeVisible();
  await openPicker(page);
  await page.getByRole("radio", { name: /DeepSeek Flash/ }).check();
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("已收到图片。", { exact: true })).toBeVisible();
});
