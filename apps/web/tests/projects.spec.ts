import { test, expect, type Locator } from "@playwright/test";
import { mkdir } from "node:fs/promises";

async function projectLabel(control: Locator, value: string) {
  if (!value) return (await control.getAttribute("aria-label")) === "记忆范围" ? "全局记忆" : "默认项目";
  if (value === "all") return "所有项目";
  if (value === "none") return "默认项目";
  const projects = await (await control.page().request.get("/api/projects")).json();
  return projects.find((p: {id: string}) => p.id === value).name as string;
}
async function selectValue(control: Locator, value: string) {
  const label = await projectLabel(control, value);
  await control.click();
  await control.page().locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText(label, {exact:true}).click();
}
async function expectValue(control: Locator, value: string) {
  await expect(control.locator("xpath=ancestor::*[contains(concat(' ',normalize-space(@class),' '),' ant-select ')][1]")).toContainText(await projectLabel(control, value));
}
async function findProject(control: Locator, name: string) {
  const projects = await (await control.page().request.get("/api/projects")).json();
  return projects.find((p: {name: string}) => p.name === name).id as string;
}

test("多文件夹项目可添加移除，输入框选择项目且首次交互后锁定", async ({ page }, testInfo) => {
  const first = testInfo.outputPath("source");
  const second = testInfo.outputPath("output");
  await mkdir(first, {recursive:true}); await mkdir(second, {recursive:true});
  await page.goto("/");
  await expect(page.getByRole("textbox", {name:"消息", exact:true})).toBeEnabled();
  const sidebar = page.locator(".desktop-sidebar");
  await sidebar.getByRole("button", {name:"新建项目", exact:true}).click();
  const dialog = page.getByRole("dialog", {name:"创建项目", exact:true});
  await dialog.getByLabel("项目名称", {exact:true}).fill("多文件夹项目");
  await page.route("**/api/folders/pick", route => route.fulfill({json:{path:first}}));
  await expect(dialog.getByText("此电脑", {exact:true})).toBeVisible();
  await dialog.getByRole("button", {name:"添加", exact:true}).click();
  await expect(dialog.getByText(first, {exact:true})).toBeVisible();
  await dialog.getByRole("button", {name:"输入文件夹路径", exact:true}).click();
  await dialog.getByLabel("文件夹路径", {exact:true}).fill(second);
  await dialog.getByRole("button", {name:"添加路径", exact:true}).click();
  await dialog.getByRole("button", {name:`移除文件夹 ${first}`, exact:true}).click();
  await expect(dialog.getByText(first, {exact:true})).toHaveCount(0);
  await dialog.getByRole("button", {name:"添加文件夹", exact:true}).click();
  await expect(dialog.getByText(first, {exact:true})).toBeVisible();
  await page.screenshot({path:testInfo.outputPath("project-folders-editor.png")});
  await dialog.getByRole("button", {name:"创建项目", exact:true}).click();
  await expect(dialog).toHaveCount(0);
  const project = page.getByRole("combobox", {name:"对话项目", exact:true});
  const id = await findProject(project, "多文件夹项目");
  await expect(page.locator(".project-folder-summary")).toHaveCount(0);
  await page.locator(".project-workspace").hover();
  await expect(page.getByRole("tooltip")).toHaveCount(0);
  await project.hover();
  await expect(page.getByRole("tooltip")).toHaveCount(0);
  await selectValue(project, "default"); await expectValue(project, "default");
  await selectValue(project, id); await expectValue(project, id);
  await page.getByRole("textbox", {name:"消息", exact:true}).fill("验证项目文件夹");
  await page.getByRole("button", {name:"发送消息", exact:true}).click();
  await expect(page.getByText("已收到，验证项目文件夹", {exact:true})).toBeVisible();
  await expect(project).toBeDisabled();
  await page.reload(); await expect(project).toBeDisabled();
  await expectValue(project, id);
  await page.screenshot({path:testInfo.outputPath("project-folders-locked.png")});
});

test("项目会话、归属调整与项目记忆可持久化且相互隔离", async ({ page }, testInfo) => {
  await page.goto("/");
  const sidebar = page.locator(".desktop-sidebar");
  await expect(page.getByRole("textbox", { name: "消息", exact: true })).toBeEnabled();
  await sidebar.getByRole("button", { name: "新建项目", exact: true }).click();
  let dialog = page.getByRole("dialog", { name: "创建项目", exact: true });
  await dialog.getByLabel("项目名称", { exact: true }).fill("项目维度验收 A");
  await dialog.getByRole("button", { name: "创建项目", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  const filter = page.getByRole("combobox", { name: "对话项目" });
  const projectA = await findProject(filter, "项目维度验收 A");
  await page.getByRole("textbox", { name: "消息", exact: true }).fill("项目 A 的对话");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(page.getByText("已收到，项目 A 的对话", { exact: true })).toBeVisible();
  await sidebar.getByRole("button", { name: "设置", exact: true }).click();
  const scope = page.getByRole("combobox", { name: "记忆范围" });
  await expectValue(scope, "");
  const addMemory = page.getByRole("button", { name: "添加记忆", exact: true });
  await expect(addMemory).toHaveCSS("font-size", "14px");
  await addMemory.click();
  dialog = page.getByRole("dialog", { name: "添加记忆", exact: true });
  await dialog.getByLabel("名称", { exact: true }).fill("project_language");
  await dialog.getByLabel("要记住的内容", { exact: true }).fill("仅项目 A 使用 Java");
  await selectValue(dialog.getByRole("combobox", { name: "关联项目" }), projectA);
  await dialog.getByRole("combobox", { name: "关联项目" }).press("Escape");
  await dialog.getByRole("button", { name: "保存记忆" }).click();
  await expect(page.getByText("仅项目 A 使用 Java", { exact: true })).toBeVisible();
  await expectValue(scope, projectA);
  await page.reload();
  await expectValue(scope, "");
  await expect(page.getByText("仅项目 A 使用 Java", { exact: true })).toHaveCount(0);
  await selectValue(scope, projectA);
  await expect(page.getByText("仅项目 A 使用 Java", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "返回", exact: true }).click();
  await sidebar.getByRole("button", { name: "新建项目", exact: true }).click();
  dialog = page.getByRole("dialog", { name: "创建项目", exact: true });
  await dialog.getByLabel("项目名称", { exact: true }).fill("项目维度验收 B");
  await dialog.getByRole("button", { name: "创建项目", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  const projectB = await findProject(filter, "项目维度验收 B");
  await expect(sidebar.locator(".sidebar-conversations").getByRole("button", { name: "项目 A 的对话", exact: true })).toBeVisible();
  const thread = sidebar.locator(".sidebar-conversations").getByRole("button", { name: "项目 A 的对话", exact: true });
  await thread.click();
  await expect(page.getByRole("combobox", { name: "对话项目", exact: true })).toBeDisabled();
  await expectValue(page.getByRole("combobox", { name: "对话项目", exact: true }), projectA);
  await thread.click({button: "right"});
  await expect(page.getByRole("menuitem", {name: "调整项目", exact: true})).toHaveCount(0);
  await page.keyboard.press("Escape");
  await sidebar.getByRole("button", {name:"在项目 项目维度验收 B 中新建对话", exact:true}).click();
  await expect(sidebar.locator(".sidebar-conversations").getByRole("button", {name: "项目 A 的对话", exact: true})).toBeVisible();
  await expect(page.getByRole("combobox", {name: "对话项目", exact: true})).toBeEnabled();
  await sidebar.locator(".sidebar-conversations").getByRole("button", {name: "项目 A 的对话", exact: true}).click();
  await page.reload();
  await expectValue(filter, projectA);
  await expect(page.getByText("已收到，项目 A 的对话", {exact:true})).toBeVisible();
  await sidebar.getByRole("button", { name: "设置", exact: true }).click();
  await expectValue(scope, "");
  await selectValue(scope, projectA);
  await expect(page.getByText("仅项目 A 使用 Java", { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("project-memory.png"), fullPage: true });
  await page.getByRole("listitem").filter({ hasText: "仅项目 A 使用 Java" }).getByRole("button", { name: "删除记忆", exact: true }).click();
  await page.getByRole("dialog", { name: "删除记忆", exact: true }).getByRole("button", { name: "确认删除", exact: true }).click();
  await expect(page.getByText("记忆已删除。", { exact: true })).toBeVisible();
});

test("手机可创建项目且不同项目的新会话草稿隔离", async ({ page }, testInfo) => {
  const a = await (await page.request.post("/api/projects", { data: { name: "手机项目 A" } })).json();
  const b = await (await page.request.post("/api/projects", { data: { name: "手机项目 B" } })).json();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await expect(input).toBeEnabled();
  async function choose(id: string) {
    await page.getByRole("button", { name: "打开会话列表", exact: true }).click();
    const drawer = page.getByRole("dialog", { name: "会话列表", exact: true });
    const projectName = id === a.id ? "手机项目 A" : "手机项目 B";
    await drawer.getByRole("button", {name:`在项目 ${projectName} 中新建对话`, exact:true}).click();
  }
  await choose(a.id); await input.fill("A 项目草稿");
  await choose(b.id); await expect(input).toHaveValue(""); await input.fill("B 项目草稿");
  await choose(a.id); await expect(input).toHaveValue("A 项目草稿");
  await page.getByRole("button", { name: "打开会话列表", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "会话列表", exact: true });
  await drawer.getByRole("button", { name: "新建项目", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "创建项目", exact: true });
  await dialog.getByLabel("项目名称", { exact: true }).fill("手机新建项目");
  await dialog.getByRole("button", { name: "创建项目", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(drawer.getByRole("button", {name:"项目 手机新建项目", exact:true})).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("projects-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
});


test("空项目入口仅打开草稿，发送后才保存正式会话", async ({page}) => {
  const project = await (await page.request.post("/api/projects", {data:{name:"空项目草稿验证"}})).json();
  const before = await (await page.request.get("/api/threads")).json();
  await page.goto("/");
  const sidebar = page.locator(".desktop-sidebar");
  const folder = sidebar.getByRole("button", {name:"项目 空项目草稿验证", exact:true});
  await folder.click();
  const empty = sidebar.getByRole("button", {name:"空项目 空项目草稿验证，打开对话", exact:true});
  await expect(empty).toHaveText("空");
  await expect(sidebar.getByText("新建第一条对话", {exact:true})).toHaveCount(0);
  await empty.click();
  const input = page.getByRole("textbox", {name:"消息", exact:true});
  await expect(input).toBeFocused();
  await expectValue(page.getByRole("combobox", {name:"对话项目", exact:true}), project.id);
  await input.fill("尚未发送的项目草稿");
  const during = await (await page.request.get("/api/threads")).json();
  expect(during.length).toBe(before.length);
  expect(during.filter((t: {project_id:string}) => t.project_id === project.id)).toHaveLength(0);
  await input.press("Enter");
  await expect(page.getByText("已收到，尚未发送的项目草稿", {exact:true})).toBeVisible();
  const after = await (await page.request.get("/api/threads")).json();
  expect(after.filter((t: {project_id:string}) => t.project_id === project.id)).toHaveLength(1);
  await expect(empty).toHaveCount(0);
});
