import { test, expect } from "@playwright/test";

test("置顶对话在独立分类显示，并在刷新后保留状态", async ({ page, request }) => {
  // Keep the test independent of any conversations created by other tests.
  const existing = await (await request.get("/api/threads")).json();
  for (const thread of existing) await request.put(`/api/threads/${thread.id}/pin`, { data: { pinned: true } });
  const project = await (await request.post("/api/projects", { data: { name: "置顶测试项目" } })).json();
  const emptyProject = await (await request.post("/api/projects", { data: { name: "置顶空项目" } })).json();
  const thread = await (await request.post("/api/threads", { data: { project_id: project.id } })).json();
  await request.patch(`/api/threads/${thread.id}`, { data: { title: "项目置顶会话" } });

  await page.goto("/");
  const sidebar = page.locator(".desktop-sidebar");
  await sidebar.getByRole("button", { name: `项目 ${project.name}`, exact: true }).click();
  await sidebar.getByRole("button", { name: `项目 ${emptyProject.name}`, exact: true }).click();
  await expect(sidebar.getByRole("button", { name: `空项目 ${emptyProject.name}，打开对话` })).toHaveText("空");
  const projectSection = sidebar.getByRole("button", { name: `项目 ${project.name}`, exact: true }).locator("xpath=ancestor::section[1]");
  const conversations = sidebar.getByRole("region", { name: "对话" });
  await expect(projectSection.getByRole("button", { name: "项目置顶会话", exact: true })).toBeVisible();
  await expect(conversations.getByRole("button", { name: "项目置顶会话", exact: true })).toBeVisible();
  await projectSection.getByRole("button", { name: "置顶 项目置顶会话" }).click();
  const pinned = sidebar.getByRole("region", { name: "置顶" });
  await expect(pinned.getByRole("button", { name: "项目置顶会话", exact: true })).toBeVisible();
  await pinned.getByRole("button", { name: "项目置顶会话", exact: true }).hover();
  await expect(page.getByRole("tooltip").filter({ hasText: "置顶测试项目" })).toBeVisible();
  await expect(projectSection.getByText("已全部置顶")).toBeVisible();
  await expect(conversations.getByText("已全部置顶")).toBeVisible();
  await expect(conversations.getByRole("button", { name: "项目置顶会话", exact: true })).toHaveCount(0);
  await page.reload();
  await expect(pinned.getByRole("button", { name: "项目置顶会话", exact: true })).toBeVisible();
  await pinned.getByRole("button", { name: "取消置顶 项目置顶会话" }).click();
  await expect(conversations.getByRole("button", { name: "项目置顶会话", exact: true })).toBeVisible();
  await expect(projectSection.getByRole("button", { name: "项目置顶会话", exact: true })).toBeVisible();
  for (const item of await (await request.get("/api/threads")).json()) {
    if (item.pinned) await request.put(`/api/threads/${item.id}/pin`, { data: { pinned: false } });
  }
  await page.reload();
  await expect(pinned).toHaveCount(0);
});
