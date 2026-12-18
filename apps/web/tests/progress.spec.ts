import { test, expect, type Locator } from "@playwright/test";

test("任务进度只显示最新清单，默认折叠并可展开", async ({ page }, testInfo) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await expect(input).toBeEnabled();
  await input.fill("任务进度验证");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  const progress = page.getByRole("region", { name: "任务进度" });
  await expect(progress.locator(".task-progress-compact-icon")).toBeVisible();
  await expect(page.locator(".composer-task-progress").getByRole("region", { name: "任务进度" })).toHaveCount(1);
  await expect(page.locator(".assistant-turn").getByRole("region", { name: "任务进度" })).toHaveCount(0);
  await expect.poll(async () => (await progress.boundingBox())?.height).toBe(26);
  const progressBox = await progress.boundingBox();
  const composerBox = await page.locator(".composer-region").boundingBox();
  const inputBox = await input.boundingBox();
  expect(progressBox!.height).toBe(26);
  await expect(progress).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(page.locator(".composer-task-progress")).not.toHaveCSS("box-shadow", "none");
  const cornerRadius = await page.locator(".composer-region").evaluate((element) => parseFloat(getComputedStyle(element).borderTopLeftRadius));
  expect(Math.abs(progressBox!.x - composerBox!.x - cornerRadius)).toBeLessThan(1);
  expect(Math.abs(composerBox!.width - progressBox!.width - 2 * cornerRadius)).toBeLessThan(1);
  expect(progressBox!.y + progressBox!.height).toBeLessThanOrEqual(inputBox!.y);
  await expect(progress.getByRole("button", { name: "展开任务进度" })).toHaveAttribute("aria-expanded", "false");
  await expect(progress.locator(".task-progress-panel")).toHaveAttribute("inert", "");
  async function animatedToggle() {
    const samples = await progress.evaluate(async (element) => {
      const samples: number[] = [];
      const opacities: number[] = [];
      const button = element.querySelector(".task-progress-icon-button") as HTMLButtonElement;
      const closing = button.getAttribute("aria-expanded") === "true";
      button.click();
      const start = performance.now();
      while (performance.now() - start < 450) {
        await new Promise(requestAnimationFrame);
        if (closing && performance.now() - start > 40 && performance.now() - start < 180 &&
            !element.querySelector(".task-progress-panel.expanded")) throw new Error("Content disappeared during collapse");
        samples.push(Math.round(element.getBoundingClientRect().height));
        opacities.push(Math.round(Number(getComputedStyle(element.querySelector(".task-progress-heading")!).opacity) * 100));
      }
      return { heights: [...new Set(samples)], opacities: [...new Set(opacities)] };
    });
    expect(samples.heights.length).toBeGreaterThan(2);
    expect(samples.opacities.length).toBeGreaterThan(2);
  }
  const collapsedIcon = await progress.locator(".task-progress-compact-icon").boundingBox();
  const iconHandle = await progress.locator(".task-progress-compact-icon").elementHandle();
  const collapsedTransform = await progress.locator(".task-progress-compact-icon").evaluate((element) => getComputedStyle(element).transform);
  expect(Math.abs(collapsedIcon!.x + collapsedIcon!.width / 2 - (progressBox!.x + progressBox!.width / 2))).toBeLessThan(1);
  await animatedToggle();
  const expandedIcon = await progress.locator(".task-progress-compact-icon").boundingBox();
  expect(await iconHandle!.evaluate((element) => element === element.closest(".task-progress")?.querySelector(".task-progress-compact-icon"))).toBe(true);
  expect(await progress.locator(".task-progress-compact-icon").evaluate((element) => getComputedStyle(element).transform)).not.toBe(collapsedTransform);
  expect(Math.abs(collapsedIcon!.x - expandedIcon!.x)).toBeLessThan(1);
  const expandedBox = await progress.boundingBox();
  expect(Math.abs((collapsedIcon!.y - progressBox!.y) - (expandedIcon!.y - expandedBox!.y))).toBeLessThan(1);
  await expect(progress).toContainText("2 / 2 已完成");
  await expect(progress.locator("ol")).toBeVisible();
  await expect(progress.locator("ol")).toContainText("查阅资料");
  const panel = progress.locator(".task-progress-panel");
  await panel.locator("ol").evaluate((list) => {
    for (let i = 0; i < 20; i++) list.appendChild(list.firstElementChild!.cloneNode(true));
  });
  await expect.poll(async () => panel.evaluate((element) => element.getBoundingClientRect().height)).toBe(220);
  expect(await panel.locator(":scope > div").evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  await panel.locator("ol").evaluate((list) => { while (list.children.length > 2) list.lastElementChild!.remove(); });
  await animatedToggle();
  const toolCards = page.locator(".assistant-turn .tool-card:not([inert] *)");
  const toolHistory = page.getByRole("button", { name: /^已完成，(展开|收起)执行过程$/ });
  const executionEntries = page.locator(".assistant-turn :is(.thinking-content, .execution-message, .tool-card > summary):not([inert] *)");
  await expect(page.getByText("任务步骤已处理。", { exact: true })).toBeVisible();
  await expect(toolHistory).toHaveAttribute("aria-expanded", "false");
  await expect(toolHistory).toHaveText("已完成");
  await expect(toolCards).toHaveCount(0);
  await expect(executionEntries).toHaveCount(0);
  await expect(page.getByText("我会先整理任务步骤。", { exact: true })).toHaveCount(0);
  await toolHistory.click();
  await expect(toolCards).toHaveCount(2);
  await expect(executionEntries).toHaveText([
    "整理初始步骤。", "我会先整理任务步骤。", /更新任务进度/, "核对完成步骤。", /更新任务进度/, "整理最终回复。",
  ]);
  const replyColor = await page.getByText("任务步骤已处理。", { exact: true })
    .evaluate((element) => getComputedStyle(element).color);
  await expect(page.getByText("我会先整理任务步骤。", { exact: true })).toHaveCSS("color", replyColor);
  await toolCards.last().locator("summary").click();
  await expect(toolCards.last().getByRole("group", { name: "更新任务进度详情" })).toContainText('"status": "done"');
  await toolCards.first().locator("summary").click();
  await expect(toolCards.first().getByRole("group", { name: "更新任务进度详情" })).toContainText('"status": "running"');
  await toolHistory.click();
  await expect(executionEntries).toHaveCount(0);
  await page.reload();
  await expect(progress.locator(".task-progress-compact-icon")).toBeVisible();
  await expect(toolHistory).toHaveAttribute("aria-expanded", "false");
  await expect(executionEntries).toHaveCount(0);
  await input.fill("普通问候");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(page.getByText("已收到，普通问候", { exact: true })).toBeVisible();
  await expect(progress).toHaveCount(1);
  await expect(page.locator(".assistant-turn").getByRole("region", { name: "任务进度" })).toHaveCount(0);
  await input.fill("任务进度验证");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(progress).toHaveCount(1);
  await expect(progress.locator(".task-progress-compact-icon")).toBeVisible();
  await expect(page.locator(".assistant-turn").getByRole("region", { name: "任务进度" })).toHaveCount(0);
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
  await expect(page.locator(".composer-task-progress").getByRole("region", { name: "任务进度" })).toBeVisible();
  const toolCards = page.locator(".assistant-turn .tool-card");
  await expect(toolCards).toHaveCount(1);
  await page.getByRole("button", { name: "停止任务", exact: true }).click();
  await expect(progress.locator(".task-progress-current")).toContainText("未完成");
  await progress.getByRole("button", { name: "展开任务进度" }).click();
  await expect(progress.locator("ol .task-step.failed")).toHaveCount(2);
  await expect(toolCards).toHaveCount(0);
  await page.reload();
  await expect(progress.getByRole("button", { name: "展开任务进度" })).toHaveAttribute("aria-expanded", "false");
  await progress.getByRole("button", { name: "展开任务进度" }).click();
  await expect(progress.locator("ol .task-step.failed")).toHaveCount(2);
  await expect(progress).toContainText("任务已停止");
  await page.screenshot({ path: testInfo.outputPath("task-progress-mobile.png") });
});

test("执行过程、思考和工具详情在展开与收起时都有高度过渡", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await input.fill("任务进度验证");
  await input.press("Enter");
  await expect(page.locator(".reply-status")).toHaveText("已完成");
  await page.reload();
  await expect(page.getByText("任务步骤已处理。", { exact: true })).toBeVisible();

  async function toggleWithTransition(control: Locator, wholeHistory = false) {
    const heights = await control.evaluate(async (element, wholeHistory) => {
      const panel = wholeHistory
        ? element.closest(".assistant-turn")!.querySelector(".tool-history-content")!
        : element.parentElement!;
      const height = () => panel.getBoundingClientRect().height;
      const samples = [height()];
      (element as HTMLElement).click();
      const started = performance.now();
      do {
        await new Promise(requestAnimationFrame);
        samples.push(height());
      } while (performance.now() - started < 350);
      return [...new Set(samples.map(Math.round))];
    }, wholeHistory);
    expect(heights.length, `Observed heights: ${heights.join(", ")}`).toBeGreaterThan(2);
  }

  const history = page.getByRole("button", { name: /^已完成，(展开|收起)执行过程$/ });
  await toggleWithTransition(history, true);
  for (const selector of [".thinking-disclosure > summary", ".tool-card > summary"]) {
    const summary = page.locator(selector).first();
    await toggleWithTransition(summary);
    await toggleWithTransition(summary);
  }
  await toggleWithTransition(history, true);
  await expect(history).toHaveAttribute("aria-expanded", "false");

  await history.evaluate(async (element) => {
    const button = element as HTMLButtonElement;
    for (let click = 0; click < 3; click += 1) {
      button.click();
      await new Promise(requestAnimationFrame);
    }
  });
  await expect(history).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator(".assistant-turn .tool-card:visible")).toHaveCount(2);
});
