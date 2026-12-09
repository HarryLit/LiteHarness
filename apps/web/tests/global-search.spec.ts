import { test, expect } from "@playwright/test";

test("搜索结果显示匹配正文并突出关键词，不展示项目", async ({page}) => {
  await page.route("**/api/search/threads?*", route => route.fulfill({json:{items:[{
    thread:{id:"search-preview", title:"普通对话标题", project_id:"default"},
    preview:"这是 AI 正文中的搜索关键词，保留上下文。",
  }]}}));
  await page.goto("/");
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog", {name:"全局搜索"});
  await dialog.getByRole("searchbox", {name:"搜索对话"}).fill("搜索关键词");
  const result = dialog.locator(".global-search-result");
  await expect(result).toContainText("普通对话标题");
  await expect(result.locator("p mark")).toHaveText("搜索关键词");
  await expect(result.locator("small")).toHaveCount(0);
  await expect(result).not.toContainText("默认项目");
});

test("搜索遮罩淡色半透明，窗体使用 25px 磨砂", async ({page}) => {
  await page.goto("/");
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog", {name:"全局搜索"});
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveCSS("backdrop-filter", "blur(25px)");
  const backdrop = await dialog.evaluate(element => {
    const style = getComputedStyle(element, "::backdrop");
    return {background:style.backgroundColor, filter:style.backdropFilter};
  });
  expect(backdrop).toEqual({background:"rgba(27, 39, 58, 0.06)", filter:"none"});
});

test("项目层级、顶部全局搜索、正文匹配及键盘跳转", async ({page}, testInfo) => {
  const project = await (await page.request.post("/api/projects", {data:{name:"层级搜索项目"}})).json();
  const thread = await (await page.request.post("/api/threads", {data:{project_id:project.id}})).json();
  await page.request.post("/api/chat", {multipart:{thread_id:thread.id, message:"搜索标题样本"}});
  await page.request.post("/api/chat", {multipart:{thread_id:thread.id, message:"正文跨项目唯一内容"}});
  const ordinary = await (await page.request.post("/api/threads")).json();
  await page.request.patch(`/api/threads/${ordinary.id}`, {data:{title:"默认项目直接显示"}});
  await page.goto("/");
  const sidebar = page.locator(".desktop-sidebar");
  await expect(sidebar.getByRole("button", {name:"默认项目直接显示", exact:true})).toBeVisible();
  const folder = sidebar.getByRole("button", {name:"项目 层级搜索项目", exact:true});
  await expect(folder).toHaveAttribute("aria-expanded", "false");
  const conversations = sidebar.locator(".sidebar-conversations");
  await expect(sidebar.getByRole("heading", {name:"项目", exact:true})).toHaveCSS("font-size", "14px");
  await expect(sidebar.getByRole("heading", {name:"对话", exact:true})).toHaveCSS("font-size", "14px");
  await expect(sidebar.getByRole("heading", {name:/^(今天|昨天|最近 7 天|更早)$/})).toHaveCount(0);
  await expect(conversations.getByRole("button", {name:"搜索标题样本", exact:true})).toBeVisible();
  await expect(sidebar.locator(".project-tree-children").filter({hasText:"搜索标题样本"})).toHaveAttribute("aria-hidden", "true");
  await folder.click();
  await expect(folder).toHaveAttribute("aria-expanded", "true");
  await expect(sidebar.locator(".project-tree-children.expanded").filter({hasText:"搜索标题样本"})).toHaveCSS("opacity", "1");
  const projectChildren = sidebar.locator(".project-tree-children.expanded").filter({hasText:"搜索标题样本"});
  const projectEntry = projectChildren.getByRole("button", {name:"搜索标题样本", exact:true});
  const conversationEntry = conversations.getByRole("button", {name:"搜索标题样本", exact:true});
  await expect(projectEntry).toBeVisible();
  await expect(conversationEntry).toBeVisible();
  const entryStyles = await Promise.all([projectEntry, conversationEntry].map((entry) => entry.evaluate((element) => {
    const style = getComputedStyle(element);
    return {height:style.height, fontSize:style.fontSize, gap:style.gap};
  })));
  expect(entryStyles[0]).toEqual(entryStyles[1]);
  await expect(sidebar.getByRole("button", {name:"新建对话", exact:true})).toHaveCSS("height", "38px");
  await expect(projectChildren.getByRole("button", {name:"默认项目直接显示", exact:true})).toHaveCount(0);
  await expect(conversations.getByRole("button", {name:"默认项目直接显示", exact:true})).toBeVisible();
  const collapse = sidebar.getByRole("button", {name:"收起侧栏", exact:true});
  const search = sidebar.getByRole("button", {name:"全局搜索", exact:true});
  const left = await collapse.boundingBox(); const right = await search.boundingBox();
  expect(Math.abs(left!.y-right!.y)).toBeLessThan(2); expect(right!.x).toBeGreaterThan(left!.x);
  await page.screenshot({path:testInfo.outputPath("project-tree-desktop.png")});
  await search.click();
  const dialog = page.getByRole("dialog", {name:"全局搜索", exact:true});
  const input = dialog.getByRole("searchbox", {name:"搜索对话", exact:true});
  await expect(input).toBeFocused(); await input.fill("正文跨项目唯一内容");
  const result = dialog.getByRole("button", {name:/搜索标题样本/});
  await expect(result).toBeVisible();
  await expect(dialog).toHaveCSS("backdrop-filter", "blur(25px)");
  const backdrop = await dialog.evaluate(element => {
    const style = getComputedStyle(element, "::backdrop");
    return { background: style.backgroundColor, filter: style.backdropFilter };
  });
  expect(backdrop).toEqual({ background: "rgba(27, 39, 58, 0.06)", filter: "none" });
  await page.screenshot({path:testInfo.outputPath("global-search-glass.png")});
  await input.press("Enter"); await expect(dialog).toHaveCount(0);
  await expect(page.getByText("已收到，正文跨项目唯一内容", {exact:true})).toBeVisible();
  await collapse.click(); await page.keyboard.press("Control+k");
  await expect(dialog).toBeVisible(); await page.keyboard.press("Escape"); await expect(dialog).toHaveCount(0);
  await page.setViewportSize({width:390,height:844});
  await page.getByRole("button", {name:"打开会话列表", exact:true}).click();
  await page.getByRole("dialog", {name:"会话列表", exact:true}).getByRole("button", {name:"全局搜索", exact:true}).click();
  await expect(dialog).toBeVisible(); await input.fill("不存在的搜索内容");
  await expect(dialog.getByText("没有找到相关对话", {exact:true})).toBeVisible();
  await page.screenshot({path:testInfo.outputPath("global-search-mobile.png")});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
});
