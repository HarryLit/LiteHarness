import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";

const pixel = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==",
  "base64",
);

async function send(page: import("@playwright/test").Page, text: string) {
  await page.getByRole("textbox", { name: "消息" }).fill(text);
  await page.getByRole("button", { name: "发送消息" }).click();
}

test("手机输入区工具栏保持单行且图标入口可用", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/");
  const permission = page.getByRole("combobox", { name: "工具权限" });
  const project = page.getByRole("combobox", { name: "对话项目" });
  const context = page.getByRole("button", { name: "上下文管理" });
  const model = page.getByRole("button", { name: "切换模型" });
  await expect(permission).toBeEnabled();
  await expect(page.locator(".project-workspace .ant-select-content")).toBeVisible();
  await expect(page.locator(".project-workspace")).toContainText("默认项目");
  const boxes = await Promise.all([permission, project, context, model].map((item) => item.boundingBox()));
  expect(boxes.every((box) => box && box.x >= 0 && box.x + box.width <= 320)).toBeTruthy();
  expect(Math.max(...boxes.map((box) => box!.y)) - Math.min(...boxes.map((box) => box!.y))).toBeLessThan(12);
  await expect(page.locator(".context-trigger > span")).toBeHidden();
  await expect(page.locator(".composer-model-name")).toBeHidden();
  expect(await model.evaluate((element) => getComputedStyle(element).getPropertyValue("-webkit-tap-highlight-color"))).toBe("rgba(0, 0, 0, 0)");
  await project.click();
  await expect(page.locator(".conversation-project-select")).toHaveCSS("outline-color", "rgb(136, 139, 145)");
  await expect(page.locator(".conversation-project-select")).toHaveCSS("outline-width", "2px");
  await expect(page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("默认项目", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await context.click();
  await expect(page.getByRole("heading", { name: "上下文管理" })).toBeVisible();
  await page.keyboard.press("Escape");
  await model.click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("手机会话菜单底部紧凑且弹窗圆角加大", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "打开会话列表" }).click();
  const dialog = page.getByRole("dialog", { name: "会话列表" });
  await expect(dialog).toHaveCSS("border-radius", "24px");
  const library = await dialog.getByRole("button", { name: "资料库" }).boundingBox();
  const settings = await dialog.getByRole("button", { name: "设置" }).boundingBox();
  expect(library && settings).toBeTruthy();
  expect(settings!.y - (library!.y + library!.height)).toBeGreaterThan(0);
  await dialog.getByRole("button", { name: "设置" }).click();
  await expect(page.getByRole("region", { name: "设置" })).toBeVisible();
});

test("对话地址支持刷新、切换和浏览器前进后退", async ({ page }) => {
  await page.goto("/");
  await send(page, "URL 恢复第一条对话");
  await expect(page.getByText("已收到，URL 恢复第一条对话")).toBeVisible();
  const firstUrl = new URL(page.url());
  expect(firstUrl.hash).toMatch(/^#\/chat\/.+/);
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await send(page, "URL 恢复第二条对话");
  await expect(page.getByText("已收到，URL 恢复第二条对话")).toBeVisible();
  const secondUrl = new URL(page.url());
  expect(secondUrl.hash).toMatch(/^#\/chat\/.+/);
  expect(secondUrl.hash).not.toBe(firstUrl.hash);
  await page.goto(firstUrl.href);
  await expect(page.getByText("已收到，URL 恢复第一条对话")).toBeVisible();
  await page.reload();
  await expect(page.getByText("已收到，URL 恢复第一条对话")).toBeVisible();
  await page.getByRole("button", { name: "URL 恢复第二条对话", exact: true }).click();
  await expect(page.getByText("已收到，URL 恢复第二条对话")).toBeVisible();
  await page.goBack();
  await expect(page.getByText("已收到，URL 恢复第一条对话")).toBeVisible();
  await page.goForward();
  await expect(page.getByText("已收到，URL 恢复第二条对话")).toBeVisible();
  await page.goto("/#/chat/missing-conversation");
  await expect(page.getByText("该对话不存在或已被删除。")).toBeVisible();
  await expect(page).toHaveURL(/\/chat\/new$/);
});

test("页面路由兼容旧链接并保留当前会话", async ({ page }) => {
  await page.goto("/");
  await send(page, "路由导航会话");
  await expect(page.getByText("已收到，路由导航会话")).toBeVisible();
  const conversationPath = new URL(page.url()).hash;
  expect(conversationPath).toMatch(/^#\/chat\/.+/);
  await page.getByRole("button", { name: "设置", exact: true }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await page.getByRole("link", { name: "Skills" }).click();
  await expect(page).toHaveURL(/\/settings\/skills$/);
  await page.reload();
  await expect(page.getByRole("region", { name: "设置" })).toBeVisible();
  await page.getByRole("button", { name: "返回", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`${conversationPath}$`));
  await expect(page.getByText("已收到，路由导航会话")).toBeVisible();
  await page.goto("/#/libraries");
  await expect(page).toHaveURL(/\/libraries$/);
  await expect(page.getByRole("heading", { name: "资料库" })).toBeVisible();
  await page.goto("/#/settings/mcp");
  await expect(page).toHaveURL(/\/settings\/mcp$/);
  await expect(page.getByRole("region", { name: "设置" })).toBeVisible();
});

test("对话中输入和清空多行草稿时输入框正常伸缩", async ({ page }) => {
  await page.goto("/");
  await send(page, "输入框伸缩测试");
  await expect(page.getByText("已收到，输入框伸缩测试")).toBeVisible();
  const input = page.getByRole("textbox", { name: "消息" });
  const initial = await input.evaluate((element) => element.getBoundingClientRect().height);
  await input.fill(Array.from({ length: 8 }, (_, index) => `第 ${index + 1} 行`).join("\n"));
  await expect.poll(() => input.evaluate((element) => element.getBoundingClientRect().height)).toBeGreaterThan(initial);
  await input.fill("");
  await expect.poll(() => input.evaluate((element) => element.getBoundingClientRect().height)).toBeLessThanOrEqual(initial + 1);
  await expect(page.getByText("已收到，输入框伸缩测试")).toBeVisible();
});

test("文字草稿跨会话隔离并在刷新后恢复", async ({ page }) => {
  await page.goto("/");
  await send(page, "草稿隔离对话");
  await expect(page.getByText("已收到，草稿隔离对话")).toBeVisible();
  await page
    .getByRole("textbox", { name: "消息" })
    .fill("第一段尚未发送\n第二行");
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "消息" })).toBeEmpty();
  await page.getByRole("textbox", { name: "消息" }).fill("另一段草稿");
  await page.getByRole("button", { name: "草稿隔离对话", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "第一段尚未发送\n第二行",
  );
  await page.reload();
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "第一段尚未发送\n第二行",
  );
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "另一段草稿",
  );
});

test("发送失败后恢复文字和图片，可明确再次发送", async ({ page }) => {
  await page.goto("/");
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "临时不可用" }),
    }),
  );
  await expect(page.getByRole("button", { name: "添加图片", exact: true })).toBeEnabled();
  await page.locator("input[type=file]").setInputFiles([
    { name: "draft.png", mimeType: "image/png", buffer: pixel },
    { name: "draft2.png", mimeType: "image/png", buffer: pixel },
  ]);
  await send(page, "保留这条请求");
  await expect(page.getByRole("alert")).toContainText("内容已恢复到草稿");
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "保留这条请求",
  );
  await expect(page.getByAltText("待发送的图片")).toHaveCount(2);
  await page.unroute("**/api/chat");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("已收到图片。")).toBeVisible();
});

test("模型并发占满时展示错误并恢复可发送状态", async ({ page }) => {
  await page.goto("/");
  let submitted = 0;
  await page.route("**/api/chat", (route) => {
    submitted++;
    return route.fulfill({
      status: 200,
      contentType: "application/x-ndjson",
      body:
        [
          { type: "start", run_id: "busy-test" },
          {
            type: "notice",
            status: "failed",
            message: "模型请求并发已达上限，请稍后重试。",
          },
          { type: "error", run_id: "busy-test" },
        ]
          .map((event) => JSON.stringify(event))
          .join("\n") + "\n",
    });
  });
  await send(page, "占满时的请求");
  await expect(page.getByRole("alert")).toContainText("模型请求并发已达上限");
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "消息" })).toBeEmpty();
  expect(submitted).toBe(1);
  await page.unroute("**/api/chat");
  await send(page, "继续发送");
  await expect(page.getByText("已收到，继续发送")).toBeVisible();
});

test("多图选择、拖拽和粘贴会追加，发送后刷新保留全部图片", async ({
  page,
}, testInfo) => {
  await page.goto("/");
  await expect(page.locator(".composer-model")).toBeVisible();
  await expect(page.locator(".topbar .model-name")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "添加图片", exact: true })).toBeEnabled();
  await expect(page.getByText(/图片.*上限/)).toHaveCount(0);
  await page.locator("input[type=file]").setInputFiles([
    { name: "one.png", mimeType: "image/png", buffer: pixel },
    { name: "two.png", mimeType: "image/png", buffer: pixel },
  ]);
  await expect(page.getByAltText("待发送的图片")).toHaveCount(2);
  const dropped = await page.evaluateHandle((bytes) => {
    const data = new DataTransfer();
    for (const name of ["three.png", "four.png"])
      data.items.add(
        new File([new Uint8Array(bytes)], name, { type: "image/png" }),
      );
    return data;
  }, Array.from(pixel));
  await page
    .locator(".composer")
    .dispatchEvent("drop", { dataTransfer: dropped });
  await expect(page.getByAltText("待发送的图片")).toHaveCount(4);
  await page
    .getByRole("textbox", { name: "消息" })
    .evaluate((element, bytes) => {
      const data = new DataTransfer();
      for (const name of ["five.png", "six.png"])
        data.items.add(
          new File([new Uint8Array(bytes)], name, { type: "image/png" }),
        );
      element.dispatchEvent(
        new ClipboardEvent("paste", {
          clipboardData: data,
          bubbles: true,
          cancelable: true,
        }),
      );
    }, Array.from(pixel));
  await expect(page.getByAltText("待发送的图片")).toHaveCount(6);
  await page.getByRole("button", { name: "移除图片" }).nth(1).click();
  await expect(page.getByAltText("待发送的图片")).toHaveCount(5);
  await expect(page.getByText("one.png", { exact: true })).toBeVisible();
  await expect(page.getByText("two.png", { exact: true })).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await page.screenshot({
    path: testInfo.outputPath("mobile-multiple-images.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("已收到图片。", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await page.reload();
  await expect(page.getByAltText("上传的图片")).toHaveCount(5);
  await expect(page.getByRole("button", { name: "编辑后发送" })).toHaveCount(0);
});

test("仅在图片达到大小限制时提示，超大图片不覆盖已选图片", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "添加图片", exact: true })).toBeEnabled();
  await page
    .locator("input[type=file]")
    .setInputFiles({ name: "kept.png", mimeType: "image/png", buffer: pixel });
  const oversized = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(
      new File([new Uint8Array(10 * 1024 * 1024 + 1)], "large.png", {
        type: "image/png",
      }),
    );
    return data;
  });
  await page
    .locator(".composer")
    .dispatchEvent("drop", { dataTransfer: oversized });
  await expect(page.locator(".attachment-item").filter({ hasText: "large.png" })).toContainText("已达图片大小上限");
  await expect(page.getByAltText("待发送的图片")).toHaveCount(2);
  await expect(page.getByText("kept.png", { exact: true })).toBeVisible();
});

test("图片达到数量上限时提示并拒绝多余图片，移除后可继续添加", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "添加图片", exact: true })).toBeEnabled();
  const input = page.locator("input[type=file]");
  await input.setInputFiles(Array.from({ length: 11 }, (_, index) => ({ name: `image-${index}.png`, mimeType: "image/png", buffer: pixel })));
  await expect(page.getByAltText("待发送的图片")).toHaveCount(10);
  const limitMessage = "最多添加 10 张图片，请删除后再添加。";
  await expect(page.locator(".attachment-count-limit")).toHaveText(limitMessage);
  await expect(page.getByRole("button", { name: "添加图片" })).toBeDisabled();
  await page.getByRole("button", { name: "添加图片" }).locator("..").hover();
  await expect(page.getByRole("tooltip")).toHaveText(limitMessage);
  await page.getByRole("button", { name: "移除图片" }).first().click();
  await expect(page.locator(".attachment-count-limit")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "添加图片" })).toBeEnabled();
  await input.setInputFiles({ name: "another.png", mimeType: "image/png", buffer: pixel });
  await expect(page.getByAltText("待发送的图片")).toHaveCount(10);
});

test("会话搜索、重命名与键盘关闭对话框", async ({ page }) => {
  await page.goto("/");
  await send(page, "重命名交互验证");
  await expect(page.getByText("已收到，重命名交互验证")).toBeVisible();
  await page.getByRole("button", { name: "会话操作" }).click();
  await page.getByRole("button", { name: "重命名会话", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "重命名会话" });
  await expect(dialog.getByLabel("会话名称")).toBeFocused();
  await dialog.getByLabel("会话名称").fill("新的项目名称");
  await dialog.getByRole("button", { name: "保存名称" }).click();
  await expect(dialog).toHaveCount(0);
  await page.reload();
  await expect(
    page.getByRole("button", { name: "新的项目名称", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Control+k");
  const search = page.getByRole("searchbox", { name: "搜索对话" });
  await expect(search).toBeFocused();
  await search.fill("不匹配任何会话");
  await expect(page.getByText("没有找到相关对话")).toBeVisible();
  await search.fill("");
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: "新的项目名称", exact: true }),
  ).toBeVisible();
  await page.locator(".desktop-sidebar").getByRole("button", {name:"新的项目名称", exact:true}).click({button:"right"});
  const renameItem = page.getByRole("menuitem", {name:"重命名", exact:true});
  for (const item of [renameItem, page.getByRole("menuitem", {name:"删除", exact:true})]) {
    const iconInset = await item.evaluate((button) => {
      const icon = button.querySelector("svg")!;
      return icon.getBoundingClientRect().left - button.getBoundingClientRect().left;
    });
    expect(iconInset).toBeCloseTo(10);
  }
  await renameItem.click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("删除会话使用确认弹窗，可取消或确认删除", async ({ page }) => {
  await page.goto("/");
  await send(page, "删除会话验证");
  await expect(page.getByText("已收到，删除会话验证")).toBeVisible();
  const thread = page.locator(".desktop-sidebar").getByRole("button", { name: "删除会话验证", exact: true });
  await expect(thread).toBeVisible();
  await thread.click({ button: "right" });
  await page.getByRole("menuitem", { name: "删除", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "删除会话" });
  await expect(dialog).toContainText("删除会话验证");
  await dialog.getByRole("button", { name: "取消" }).click();
  await expect(thread).toBeVisible();
  await thread.click({ button: "right" });
  await page.getByRole("menuitem", { name: "删除", exact: true }).click();
  await dialog.getByRole("button", { name: "确认删除" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(thread).toHaveCount(0);
});

test("Markdown 表格、代码复制与消息复制", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await send(page, "格式测试");
  await expect(page.getByRole("cell", { name: "通过" })).toBeVisible();
  await page.getByRole("button", { name: "复制代码", exact: true }).click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe("print('hello')");
  await expect(page.getByRole("button", { name: "复制回答" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "查看文档" })).toHaveAttribute(
    "target",
    "_blank",
  );
  const copy = page.locator(".message-actions").getByRole("button", { name: "复制", exact: true });
  await expect(copy).not.toHaveAttribute("title");
  await expect(copy).toHaveText("");
  await copy.hover();
  await expect(page.getByRole("tooltip")).toHaveText("复制");
  await copy.click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe("格式测试");
  await expect(page.locator(".message-sent-time")).toHaveText(/^\d{2}:\d{2}$/);
  await expect(page.getByRole("button", { name: "编辑后发送" })).toHaveCount(0);
});

test("流式阅读上翻时暂停跟随，点击后回到最新", async ({ page }) => {
  await page.goto("/");
  await send(page, "长回复滚动验证");
  await expect(page.getByText("第 15 段。", { exact: false })).toBeVisible();
  const viewport = page.locator(".conversation");
  const pageScroll = page.locator(".page-scroll");
  await viewport.hover();
  const beforeScroll = await pageScroll.evaluate((element) => element.scrollTop);
  await page.mouse.wheel(0, -800);
  await expect.poll(() => pageScroll.evaluate((element) => element.scrollTop)).toBeLessThan(beforeScroll);
  await expect(
    page.getByRole("button", { name: "回到最新消息" }),
  ).toBeVisible();
  await page.getByRole("textbox", { name: "消息" }).fill("多行内容\n".repeat(8));
  const buttonBox = await page.getByRole("button", { name: "回到最新消息" }).boundingBox();
  const composerBox = await page.locator(".composer-region").boundingBox();
  expect(buttonBox!.y + buttonBox!.height).toBeLessThanOrEqual(composerBox!.y);
  const position = await pageScroll.evaluate((element) => element.scrollTop);
  await page.waitForTimeout(300);
  expect(
    Math.abs(
      (await pageScroll.evaluate((element) => element.scrollTop)) - position,
    ),
  ).toBeLessThan(5);
  await page.getByRole("button", { name: "回到最新消息" }).click();
  await expect
    .poll(() =>
      pageScroll.evaluate(
        (element) => element.scrollHeight - element.scrollTop - element.clientHeight,
      ),
    )
    .toBeLessThan(65);
  await expect(page.getByText("第 75 段。", { exact: false })).toBeVisible();
});

test("切换会话后保留流式内容，其他会话可以独立发送", async ({ page }) => {
  await page.goto("/");
  await send(page, "长回复后台会话");
  await expect(page.getByText("第 4 段。", { exact: false })).toBeVisible();
  await page
    .getByRole("textbox", { name: "消息" })
    .fill("后台会话的下一条草稿");
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await send(page, "另一会话的独立请求");
  await expect(page.getByText("已收到，另一会话的独立请求")).toBeVisible();
  await page
    .getByRole("button", { name: "长回复后台会话", exact: true })
    .click();
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "后台会话的下一条草稿",
  );
  await expect(page.getByText("第 75 段。", { exact: false })).toBeVisible();
  await expect(page.getByText("第 1 段。", { exact: false })).toHaveCount(1);
});

test("图片预览支持 Escape 关闭和焦点恢复", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "添加图片", exact: true })).toBeEnabled();
  await page.locator("input[type=file]").setInputFiles({
    name: "preview.png",
    mimeType: "image/png",
    buffer: pixel,
  });
  const preview = page.getByRole("button", { name: "预览待发送图片" });
  await preview.click();
  await expect(page.getByRole("dialog", { name: "图片预览" })).toBeVisible();
  await expect(page.getByAltText("图片原图")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(preview).toBeFocused();
  await page.getByRole("button", { name: "移除图片" }).click();
  await expect(page.getByAltText("待发送的图片")).toHaveCount(0);
});

test("输入框随多行增长，Shift Enter 和 Ctrl Enter 均可换行", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息" });
  const initial = (await input.boundingBox())!.height;
  await input.fill("多行输入\n".repeat(12));
  expect((await input.boundingBox())!.height).toBeGreaterThan(initial);
  expect((await input.boundingBox())!.height).toBeLessThanOrEqual(191);
  await input.fill("第一行");
  await input.press("Shift+Enter");
  await input.pressSequentially("第二行");
  await expect(input).toHaveValue("第一行\n第二行");
  await input.fill("前替换后");
  await input.evaluate((element: HTMLTextAreaElement) => element.setSelectionRange(1, 3));
  await input.press("Control+Enter");
  await input.pressSequentially("中");
  await expect(input).toHaveValue("前\n中后");
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
});

test("桌面侧栏折叠状态可以恢复，快捷键打开搜索", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "收起侧栏" }).click();
  await expect(page.getByRole("button", { name: "展开侧栏" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "展开侧栏" })).toBeVisible();
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("searchbox", { name: "搜索对话" })).toBeFocused();
});

test("拖拽图片并验证不支持的文件反馈", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "消息" }).fill("保留输入内容");
  const invalid = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["text"], "notes.txt", { type: "text/plain" }));
    return data;
  });
  await page
    .locator(".composer")
    .dispatchEvent("drop", { dataTransfer: invalid });
  await expect(page.getByRole("alert")).toContainText("请选择 PNG");
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "保留输入内容",
  );
  const valid = await page.evaluateHandle((bytes) => {
    const data = new DataTransfer();
    data.items.add(
      new File([new Uint8Array(bytes)], "drop.png", { type: "image/png" }),
    );
    return data;
  }, Array.from(pixel));
  await page
    .locator(".composer")
    .dispatchEvent("dragenter", { dataTransfer: valid });
  await expect(page.getByText("松开以添加图片")).toBeVisible();
  await page
    .locator(".composer")
    .dispatchEvent("drop", { dataTransfer: valid });
  await expect(page.getByAltText("待发送的图片")).toBeVisible();
  await expect(page.getByText("松开以添加图片")).toHaveCount(0);
});

test("导出会话并在点击外部时关闭菜单", async ({ page }) => {
  await page.goto("/");
  await send(page, "导出会话验证");
  await expect(page.getByText("已收到，导出会话验证")).toBeVisible();
  const menu = page.getByRole("button", { name: "会话操作" });
  await menu.click();
  await page.getByRole("textbox", { name: "消息" }).click();
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await menu.click();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 Markdown" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("导出会话验证.md");
  const content = await readFile((await download.path())!, "utf-8");
  expect(content).toContain("已收到，导出会话验证");
});

test("双击发送不会重复提交或意外停止", async ({ page }) => {
  await page.goto("/");
  let calls = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/api/chat"))
      calls++;
  });
  await page.getByRole("textbox", { name: "消息" }).fill("长回复双击验证");
  await page.getByRole("button", { name: "发送消息" }).dblclick();
  await expect(page.getByText("第 4 段。", { exact: false })).toBeVisible();
  expect(calls).toBe(1);
  await expect(page.getByRole("button", { name: "停止任务" })).toBeEnabled();
  await page.getByRole("button", { name: "停止任务" }).click();
  await expect(page.getByText("任务已停止。", { exact: true })).toBeVisible();
});

test("手机图片预览与侧栏保持在视口内", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 720 });
  await page.goto("/");
  await page.getByRole("button", { name: "打开会话列表" }).click();
  await expect(page.getByRole("dialog", { name: "会话列表" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: "打开会话列表" }),
  ).toBeFocused();
  await page.locator("input[type=file]").setInputFiles({
    name: "mobile.png",
    mimeType: "image/png",
    buffer: pixel,
  });
  await page.getByRole("button", { name: "预览待发送图片" }).click();
  const box = (await page.getByRole("dialog").boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  expect(box.y + box.height).toBeLessThanOrEqual(720);
});

test("连接中断时恢复草稿并允许重连，重连不会自动重发", async ({ page }) => {
  await page.goto("/");
  let calls = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/api/chat"))
      calls++;
  });
  await page.route("**/api/chat", (route) => route.abort("failed"));
  await send(page, "网络中断草稿");
  await expect(page.getByRole("alert")).toContainText("内容已恢复到草稿");
  await expect(page.locator(".connection-state")).toHaveText("未连接");
  await page.unroute("**/api/chat");
  await page.getByRole("button", { name: "重试连接" }).click();
  await expect(page.getByRole("textbox", { name: "消息" })).toHaveValue(
    "网络中断草稿",
  );
  await expect(page.getByRole("button", { name: "发送消息" })).toBeEnabled();
  expect(calls).toBe(1);
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("已收到，网络中断草稿")).toBeVisible();
  expect(calls).toBe(2);
});

test("主要界面通过文字对比度和控件无障碍检查", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "有什么需要处理的？" }),
  ).toBeVisible();
  const empty = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(
    empty.violations.flatMap((violation) =>
      violation.nodes.map((node) => ({
        id: violation.id,
        target: node.target,
        issue: node.failureSummary,
      })),
    ),
  ).toEqual([]);
  await send(page, "格式测试");
  await expect(page.getByRole("cell", { name: "通过" })).toBeVisible();
  const reply = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(
    reply.violations.flatMap((violation) =>
      violation.nodes.map((node) => ({
        id: violation.id,
        target: node.target,
        issue: node.failureSummary,
      })),
    ),
  ).toEqual([]);
});

test("复制接口拒绝时回退，历史消息显示日期", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await send(page, "日期与复制验证");
  await expect(page.getByText("已收到，日期与复制验证")).toBeVisible();
  await page.evaluate(() => Object.defineProperty(navigator.clipboard, "writeText", { value: () => Promise.reject(new Error("denied")) }));
  await page.locator(".message-actions button").click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe("日期与复制验证");
  await page.route("**/api/threads/*/messages", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const yesterday = new Date();
    yesterday.setDate(yesterday.getDate() - 1);
    for (const message of body.messages) if (message.run) message.run.started_at = yesterday.toISOString();
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await expect(page.locator(".message-sent-time")).toHaveText(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/);
});
