import { test, expect } from "@playwright/test";

test("侧栏菜单可用触发按钮关闭和切换", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "菜单切换项目" } })).json();
  const thread = await (await request.post("/api/threads", { data: { project_id: project.id } })).json();
  await request.patch(`/api/threads/${thread.id}`, { data: { title: "菜单切换会话" } });
  await page.goto("/");
  const sidebar = page.locator(".desktop-sidebar");
  await sidebar.getByRole("button", { name: "项目 菜单切换项目", exact: true }).click();
  const projectSection = sidebar.getByRole("button", { name: "项目 菜单切换项目", exact: true }).locator("xpath=ancestor::section[1]");
  const projectThread = projectSection.getByRole("button", { name: "会话菜单 菜单切换会话", exact: true });
  const conversationThread = sidebar.getByRole("region", { name: "对话" }).getByRole("button", { name: "会话菜单 菜单切换会话", exact: true });
  await projectThread.locator("..").hover();
  await projectThread.click();
  const menu = page.locator(".thread-context-menu");
  await expect(menu).toBeVisible();
  await expect(projectThread).toHaveAttribute("aria-expanded", "true");
  await projectThread.click();
  await expect(menu).toHaveCount(0);
  await conversationThread.locator("..").hover();
  await conversationThread.click();
  await expect(menu).toBeVisible();
  await expect(conversationThread).toHaveAttribute("aria-expanded", "true");
  await projectThread.locator("..").hover();
  await projectThread.click();
  await expect(menu).toBeVisible();
  await expect(conversationThread).toHaveAttribute("aria-expanded", "false");
  await expect(projectThread).toHaveAttribute("aria-expanded", "true");
  await projectThread.click();
  await expect(menu).toHaveCount(0);

  const projectMenu = projectSection.getByRole("button", { name: "项目菜单 菜单切换项目", exact: true });
  await projectSection.hover();
  await projectMenu.click();
  await expect(page.getByRole("menuitem", { name: "重命名", exact: true })).toBeVisible();
  await projectMenu.click();
  await expect(page.getByRole("menuitem", { name: "重命名", exact: true })).toBeHidden();
});
