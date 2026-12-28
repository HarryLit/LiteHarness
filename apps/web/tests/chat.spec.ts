import { test, expect } from "@playwright/test";

test("修改历史提问后在新会话继续，原会话仍可打开", async ({ page }) => {
  await page.goto("/#/chat/new");
  for (const text of ["保留这条提问", "原来的提问", "后来的提问"]) {
    await page.getByRole("textbox", { name: "消息" }).fill(text);
    await page.getByRole("button", { name: "发送消息" }).click();
    await expect(page.getByText(`已收到，${text}`, { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  }
  const originalUrl = page.url();
  const original = page.locator(".message.user").filter({ hasText: "原来的提问" });
  await original.hover();
  await original.getByRole("button", { name: "修改提问" }).click();
  const dialog = page.getByRole("dialog", { name: "修改提问" });
  await expect(dialog.getByRole("textbox", { name: "提问内容" })).toHaveValue("原来的提问");
  await dialog.getByRole("textbox", { name: "提问内容" }).fill("改过的提问");
  await dialog.getByRole("button", { name: "修改并发送" }).click();
  await expect(page.getByText("已收到，改过的提问", { exact: true })).toBeVisible();
  await expect(page.locator(".message.user")).toHaveText([/保留这条提问/, /改过的提问/]);
  expect(page.url()).not.toBe(originalUrl);
  await page.goto(originalUrl);
  await expect(page.getByText("已收到，后来的提问", { exact: true })).toBeVisible();
});

test("浏览器缺少 randomUUID 时可发送新对话及后续消息", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window.crypto, "randomUUID", { value: undefined });
  });
  await page.goto("/#/chat/new");
  for (const message of ["局域网测试首条消息", "局域网测试后续消息"]) {
    await page.getByRole("textbox", { name: "消息" }).fill(message);
    await page.getByRole("button", { name: "发送消息" }).click();
    await expect(page.getByText(`已收到，${message}`, { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  }
});

test("发送消息、展示工具并在刷新后恢复会话", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "有什么需要处理的？" }),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("desktop-empty.png"),
    fullPage: true,
  });
  await page.getByRole("textbox", { name: "消息" }).fill("调用工具计算加法");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("计算结果是")).toBeVisible();
  const toolName = page.getByText("计算加法", { exact: true });
  const response = page.locator(".assistant-turn");
  await expect(response).toHaveCount(1);
  await expect(response.locator(".reply-status")).toHaveCount(1);
  await expect(response.locator(".reply-status")).toContainText("已完成");
  await expect(response.locator(".reply-elapsed")).toContainText(/用时 [1-9]\d* 秒/);
  await expect(response.locator(".reply-elapsed")).toBeVisible();
  await expect(response.locator(".tool-card")).toHaveCount(0);
  await response.getByRole("button", { name: "已完成，展开执行过程" }).click();
  await expect(toolName).toBeVisible();
  await expect(response.locator(".tool-card")).toHaveCount(1);
  await response.locator(".tool-card summary").click();
  await expect(response.getByRole("group", { name: "计算加法详情" })).toBeVisible();
  await expect(
    response.getByRole("button", { name: "复制参数" }),
  ).toBeVisible();
  await expect(
    response.getByRole("button", { name: "复制结果" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath("desktop-chat.png"),
    fullPage: true,
  });
  await page.reload();
  await expect(page.getByText("计算结果是")).toBeVisible();
  await expect(page.locator(".reply-elapsed")).toContainText(/用时 [1-9]\d* 秒/);
  await expect(toolName).toHaveCount(0);
  await expect(page.locator(".thinking")).toHaveCount(0);
  await page.getByRole("button", { name: "已完成，展开执行过程" }).click();
  await expect(page.getByText("思考过程", { exact: false })).toBeVisible();
  expect(errors).toEqual([]);
});

test("长思考在卡片内滚动，到底后接着滚动聊天区", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息" });
  await input.fill("长思考");
  await input.press("Enter");
  await expect(page.getByText("分析完成。", { exact: true })).toBeVisible();
  const history = page.getByRole("button", { name: /^已完成，(展开|收起)执行过程$/ });
  const summary = page.locator(".thinking-disclosure > summary");
  await expect(history).toHaveAttribute("aria-expanded", "false");
  await expect(summary).toHaveCount(0);
  await history.click();
  await expect(summary).toHaveAttribute("aria-expanded", "false");
  const readThinkingGap = () => summary.evaluate((element) => {
    const disclosure = element.parentElement!;
    const reply = disclosure.closest(".message-body")!.querySelector(".markdown")!;
    return reply.getBoundingClientRect().top - disclosure.getBoundingClientRect().bottom;
  });
  await expect.poll(readThinkingGap).toBe(9);
  await summary.click();
  const content = page.getByRole("group", { name: "思考内容" });
  await expect.poll(readThinkingGap).toBe(9);
  await expect(summary.locator("xpath=..")).toHaveCSS("margin-left", "0px");
  await expect(content).toHaveCSS("margin-inline-start", "7px");
  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 600 }]) {
    await page.setViewportSize(viewport);
    await expect(content).toBeVisible();
    const { clientHeight, scrollHeight } = await content.evaluate((element) => ({
      clientHeight: element.clientHeight,
      scrollHeight: element.scrollHeight,
    }));
    expect(clientHeight).toBeLessThanOrEqual(Math.min(320, viewport.height * 0.45));
    expect(scrollHeight).toBeGreaterThan(clientHeight);
  }
  await content.press("End");
  await expect.poll(() => content.evaluate((element) => (
    element.scrollHeight - element.clientHeight - element.scrollTop
  ))).toBeLessThanOrEqual(1);

  await page.setViewportSize({ width: 1280, height: 800 });
  const conversation = page.getByRole("log", { name: "对话消息" });
  await expect(content).toHaveCSS("scrollbar-width", "thin");
  await expect(content).toHaveCSS(
    "scrollbar-color",
    await conversation.evaluate((element) => getComputedStyle(element).scrollbarColor),
  );
  const pageScroll = page.locator(".page-scroll");
  await pageScroll.evaluate((element) => element.scrollTo(0, 0));
  await content.hover();
  await content.evaluate((element) => { element.scrollTop = 0; });
  const initialScroll = await pageScroll.evaluate((element) => element.scrollTop);
  await page.mouse.wheel(0, 100);
  await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  expect(await pageScroll.evaluate((element) => element.scrollTop)).toBe(initialScroll);
  await content.evaluate((element) => { element.scrollTop = element.scrollHeight; });
  await page.mouse.wheel(0, 240);
  await expect.poll(() => pageScroll.evaluate((element) => element.scrollTop)).toBeGreaterThan(initialScroll);
  await history.click();
  await expect(content).toBeHidden();
  await expect(page.getByText("分析完成。", { exact: true })).toBeVisible();
});

test("长命令输出在上下边缘都能接着滚动聊天区", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息" });
  await input.fill("长命令输出");
  await input.press("Enter");
  await page.getByRole("dialog", { name: "操作授权" }).getByRole("button", { name: "允许本次" }).click();
  await expect(page.getByText("命令执行完成。", { exact: true })).toBeVisible();
  const conversation = page.getByRole("log", { name: "对话消息" });
  const pageScroll = page.locator(".page-scroll");
  await pageScroll.evaluate((element) => element.scrollTo(0, 0));
  await page.getByRole("button", { name: "已完成，展开执行过程" }).click();
  await page.locator(".tool-card summary").click();
  const output = page.getByRole("group", { name: "执行命令详情" });
  await expect(output).toBeVisible();
  expect(await output.evaluate((element) => element.scrollHeight)).toBeGreaterThan(
    await output.evaluate((element) => element.clientHeight),
  );

  const scrollbarColor = await conversation.evaluate((element) => getComputedStyle(element).scrollbarColor);
  for (const region of [output, page.locator(".code-block pre"), page.locator(".table-scroll"), input]) {
    await expect(region).toHaveCSS("scrollbar-width", "thin");
    await expect(region).toHaveCSS("scrollbar-color", scrollbarColor);
    await expect(region).toHaveCSS("overscroll-behavior-y", "auto");
  }

  const scrollTop = () => pageScroll.evaluate((element) => element.scrollTop);
  await output.hover();
  const initialScroll = await scrollTop();
  await page.mouse.wheel(0, 100);
  await expect.poll(() => output.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  expect(await scrollTop()).toBe(initialScroll);

  await output.evaluate((element) => element.scrollTo(0, element.scrollHeight));
  await page.mouse.wheel(0, 120);
  await expect.poll(scrollTop).toBeGreaterThan(initialScroll);

  await output.evaluate((element) => element.scrollTo(0, 0));
  await output.hover();
  const beforeScrollingUp = await scrollTop();
  await page.mouse.wheel(0, -120);
  await expect.poll(scrollTop).toBeLessThan(beforeScrollingUp);
});

test("新建对话、上传图片并显示回复", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /新建对话/ }).click();
  await expect(
    page.getByRole("heading", { name: "有什么需要处理的？" }),
  ).toBeVisible();
  await page.locator("input[type=file]").setInputFiles({
    name: "pixel.png",
    mimeType: "image/png",
    buffer: Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==",
      "base64",
    ),
  });
  await expect(page.getByAltText("待发送的图片")).toBeVisible();
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("已收到图片。")).toBeVisible();
  await expect(page.getByAltText("上传的图片")).toBeVisible();
  await page.reload();
  await expect(page.getByAltText("上传的图片")).toBeVisible();
});

test("停止正在执行的任务后继续发送", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /新建对话/ }).click();
  await page.getByRole("textbox", { name: "消息" }).fill("停止测试任务");
  await page.getByRole("button", { name: "发送消息" }).click();
  const stop = page.getByRole("button", { name: "停止任务" });
  await expect(stop).toBeEnabled();
  await stop.click();
  await expect(page.getByText("任务已停止。", { exact: true })).toBeVisible();
  await expect(page.getByText("用户停止", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "消息" }).fill("恢复任务");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("已收到，恢复任务")).toBeVisible();
});

test("手机布局和会话侧栏", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("textbox", { name: "消息" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await page.screenshot({
    path: testInfo.outputPath("mobile-chat.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "打开会话列表" }).click();
  await expect(
    page.getByRole("navigation", { name: "会话列表" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "关闭侧栏" }).click();
  await expect(page.getByRole("textbox", { name: "消息" })).toBeVisible();
});

test("子 Agent 写入外部文件前在主会话等待授权", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await input.fill("验证子任务写入审批");
  await input.press("Enter");
  const dialog = page.getByRole("dialog", { name: "操作授权" });
  await expect(dialog).toContainText("子 Agent申请创建文件");
  await expect(dialog).toContainText("check.txt");
  await expect(page.getByText("文件已写入", { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(dialog).toContainText("check.txt");
  await dialog.getByRole("button", { name: "允许本次" }).click();
  await expect(page.getByText("文件已写入", { exact: true })).toBeVisible();
});

test("同类授权延续到下一轮，覆盖文件仍需审批", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  const dialog = page.getByRole("dialog", { name: "操作授权" });
  const replies = page.getByText("文件已写入", { exact: true });
  async function send(text: string) {
    await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
    await input.fill(text);
    await input.press("Enter");
  }
  await send("新建授权文件 A");
  await expect(dialog).toContainText("申请创建文件");
  await dialog.getByRole("button", { name: "始终允许" }).click();
  await expect(replies).toHaveCount(1);
  await send("新建授权文件 B");
  await expect(replies).toHaveCount(2);
  await expect(dialog).toHaveCount(0);
  await send("新建授权文件 B");
  await expect(dialog).toContainText("申请覆盖文件");
  await expect(dialog.getByRole("button", { name: "切换为完全权限" })).toHaveCount(0);
  await dialog.getByRole("button", { name: "允许本次" }).click();
  await expect(replies).toHaveCount(3);
  await expect(page.locator(".composer-permission")).toContainText("工作空间");
});

test("直接执行同一个 Python 程序时，参数变化仍复用授权", async ({ page }) => {
  test.setTimeout(60_000);
  await page.goto("/#/chat/new");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  const dialog = page.getByRole("dialog", { name: "操作授权" });
  const replies = page.getByText("命令执行成功", { exact: true });
  async function send(command: string) {
    await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
    await input.fill(command);
    await input.press("Enter");
  }
  await send("验证命令审批 A");
  await expect(dialog).toContainText("申请执行命令");
  await expect(dialog).toContainText("approval-A");
  const approval = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/write-approvals/"),
  );
  await dialog.getByRole("button", { name: "始终允许" }).click();
  expect((await approval).status()).toBe(200);
  await expect(replies).toHaveCount(1, { timeout: 15_000 });
  await send("验证命令审批 A");
  await expect(replies).toHaveCount(2, { timeout: 15_000 });
  await expect(dialog).toHaveCount(0);
  await send("验证命令审批 B");
  await expect(replies).toHaveCount(3, { timeout: 15_000 });
  await expect(dialog).toHaveCount(0);
});

for (const shell of ["direct", "cmd", "bash"]) {
  test(`${shell} 命令前缀审批只在当前对话复用`, async ({ page }) => {
    test.skip(shell === "cmd" && process.platform !== "win32", "CMD requires Windows");
    test.setTimeout(90_000);
    await page.goto("/#/chat/new");
    const input = page.getByRole("textbox", { name: "消息", exact: true });
    const dialog = page.getByRole("dialog", { name: "操作授权" });
    const replies = page.getByText("前缀测试执行成功", { exact: true });
    async function send(scenario: string) {
      await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
      await input.fill(`验证前缀审批 ${shell} ${scenario}`);
      await input.press("Enter");
    }
    const always = dialog.getByRole("button", { name: "始终允许" });
    const rules = dialog.getByRole("listitem");
    await send("short");
    await expect(rules).toHaveText(["git（任意参数）"]);
    await always.click();
    await expect(replies).toHaveCount(1);
    await send("branch");
    await expect(replies).toHaveCount(2);
    await expect(dialog).toHaveCount(0);

    if (shell !== "direct") {
      await send("compound");
      await expect(rules).toHaveText(["git（任意参数）", "echo（任意参数）"]);
      await dialog.getByRole("button", { name: "允许本次" }).click();
      await expect(replies).toHaveCount(3);
      await send("compound");
      await expect(rules).toHaveCount(2);
      await always.click();
      await expect(replies).toHaveCount(4);
      await send("reordered");
      await expect(replies).toHaveCount(5);
      await expect(dialog).toHaveCount(0);

      await send("opaque");
      await expect(rules).toHaveText(["完整命令与参数"]);
      await always.click();
      await expect(replies).toHaveCount(6);
      await send("opaque");
      await expect(replies).toHaveCount(7);
      await send("opaque-change");
      await expect(rules).toHaveText(["完整命令与参数"]);
      await dialog.getByRole("button", { name: "拒绝", exact: true }).click();
      await expect(page.getByText("命令未获授权", { exact: true })).toBeVisible();
    }

    await page.getByRole("button", { name: "新建对话" }).click();
    await send("branch");
    await expect(rules).toHaveText(["git（任意参数）"]);
    await dialog.getByRole("button", { name: "拒绝", exact: true }).click();
    await expect(page.getByText("命令未获授权", { exact: true })).toBeVisible();
  });
}

test("刷新后接回同一轮长回复，关闭页面后仍可完成", async ({ page, request }) => {
  let submissions = 0;
  page.on("request", (outgoing) => {
    if (outgoing.method() === "POST" && outgoing.url().endsWith("/api/chat")) submissions++;
  });
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await input.fill("长回复刷新恢复");
  await input.press("Enter");
  const firstChunk = page.getByText("第 1 段。", { exact: false });
  await expect(firstChunk).toBeVisible();
  const id = new URL(page.url()).hash.split("/").pop();
  const resumed = page.waitForResponse((response) =>
    response.ok() && response.url().includes(`/api/threads/${id}/runs/`) && response.url().endsWith("/events"),
  );
  await page.reload();
  await resumed;
  await expect(firstChunk).toHaveCount(1);
  await expect(page.getByRole("button", { name: "停止任务" })).toBeVisible();
  await expect(page.getByText("第 15 段。", { exact: false })).toBeVisible();
  await page.close();
  await expect.poll(async () => {
    const response = await request.get(`/api/threads/${id}/messages`);
    const { thread, messages } = await response.json();
    return thread.status === "complete" && messages.some((message: { content: string }) => message.content.includes("第 75 段。"));
  }).toBe(true);
  expect(submissions).toBe(1);
});

test("完全权限由子 Agent 继承，外部写入和命令无需弹窗", async ({ page }) => {
  await page.goto("/");
  const permission = page.getByRole("combobox", { name: "工具权限" });
  await expect(permission).toBeEnabled();
  await permission.click();
  await page.getByRole("option", { name: "完全权限" }).click();
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await input.fill("验证完全权限");
  await input.press("Enter");
  const reply = page.getByRole("region", { name: "AI 回复" });
  await expect(reply.getByText("完全权限写入并核对成功", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("dialog", { name: "操作授权" })).toHaveCount(0);
  await expect(page.locator(".composer-permission")).toContainText("完全权限");
  await page.reload();
  await expect(page.locator(".composer-permission")).toContainText("工作空间");
});

test("远程请求无法启用完全权限", async ({ request }) => {
  const response = await request.post("/api/chat", {
    headers: { Origin: "https://example.com" },
    form: { thread_id: "unused", message: "验证完全权限", permission_mode: "full_access" },
  });
  expect(response.status()).toBe(403);
});
