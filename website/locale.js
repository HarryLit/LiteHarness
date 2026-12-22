(() => {
  const chinese = {
    homeTitle: "LiteHarness · 开源个人 AI 工作台",
    description: "LiteHarness 是面向个人的开源 AI Agent。通过对话搜索网页、处理文件、管理资料，在同一工作台跟进任务。",
    shareDescription: "开源个人 AI 工作台。通过对话搜索网页、处理文件、管理资料，在同一工作台跟进任务。",
    navigation: "主导航",
    github: "在 GitHub 查看源码",
    heroFirst: "开源个人",
    heroSecond: "AI 工作台",
    lead: "用对话搜索网页、处理文件并跟进任务。把对话、资料和长期记忆留在同一个工作台。",
    windowsDownload: "下载 Windows 版",
    demo: "在线体验",
    desktopMeta: "Windows x64 · Desktop 0.1.0 预览版",
    chatLink: "打开对话和任务进度截图",
    chatAlt: "LiteHarness 对话界面，左侧是项目和对话列表，右侧显示任务进度",
    chatCaption: "项目对话与任务进度",
    features: "在对话里推进任务",
    projects: "按项目组织工作",
    projectsText: "把相关对话归到项目，设置各自的工作目录，也可以置顶常用对话。",
    tools: "使用工具并跟进进度",
    toolsText: "让 Agent 搜索网页、读写文件或执行命令。在对话里查看任务进度，按需审批工具操作。",
    models: "连接你常用的模型",
    modelsText: "内置 DeepSeek、OpenAI 和 DashScope。Desktop 也支持添加 OpenAI 兼容服务。",
    context: "保留有用的上下文",
    library: "资料库",
    libraryText: "上传文档后，Agent 可以按项目检索相关片段并引用出处。",
    libraryLink: "打开资料库截图",
    libraryAlt: "资料库文件列表与检索结果",
    memory: "长期记忆",
    memoryText: "将常用偏好和项目约定保存在全局或项目记忆里，供后续对话使用。",
    memoryLink: "打开长期记忆截图",
    memoryAlt: "长期记忆设置与已保存的记忆列表",
    getDesktop: "下载 LiteHarness Desktop",
    installerMeta: "Windows x64 · 0.1.0 预览版 · Desktop 安装程序",
    getInstaller: "下载安装程序",
    releaseNotes: "版本说明",
    downloadTitle: "下载 LiteHarness Desktop",
    thanks: "感谢下载",
    downloadStatus: "下载将自动开始。若未开始，请",
    manualDownload: "手动下载",
    installNext: "下载完成后，打开安装程序即可开始安装。",
    versionMeta: "Windows x64 · 0.1.0 预览版",
  };

  const translations = [];
  for (const [marker, attribute] of [
    ["data-i18n", null],
    ["data-i18n-alt", "alt"],
    ["data-i18n-label", "aria-label"],
    ["data-i18n-content", "content"],
  ]) {
    for (const element of document.querySelectorAll(`[${marker}]`)) {
      const english = attribute ? element.getAttribute(attribute) : element.textContent;
      const translated = chinese[element.getAttribute(marker)] ?? english;
      translations.push({ element, attribute, english, translated });
    }
  }

  const switcher = document.querySelector(".language-switch");
  const switchLabel = switcher.querySelector("span");
  const localLinks = Array.from(document.querySelectorAll("a[data-locale-link]"), (link) => ({
    link,
    href: link.getAttribute("href"),
  }));

  function renderLanguage() {
    const url = new URL(window.location.href);
    const override = url.searchParams.get("locale");
    const requested = override ?? navigator.language ?? "";
    const isChinese = /^zh(?:-[a-z0-9]{1,8})*$/i.test(requested.trim());
    document.documentElement.lang = isChinese ? "zh-CN" : "en";

    for (const { element, attribute, english, translated } of translations) {
      const value = isChinese ? translated : english;
      if (attribute) element.setAttribute(attribute, value);
      else element.textContent = value;
    }

    url.searchParams.set("locale", isChinese ? "en" : "zh");
    switcher.href = url.href;
    switcher.lang = switcher.hreflang = isChinese ? "en" : "zh-CN";
    switcher.setAttribute("aria-label", isChinese ? "Switch to English" : "切换为简体中文");
    switchLabel.textContent = isChinese ? "EN" : "中文";

    for (const { link, href } of localLinks) {
      const destination = new URL(href, document.baseURI);
      if (override !== null) destination.searchParams.set("locale", isChinese ? "zh" : "en");
      link.href = destination.href;
    }
  }

  switcher.addEventListener("click", (event) => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    history.pushState(null, "", switcher.href);
    renderLanguage();
  });
  window.addEventListener("popstate", renderLanguage);
  renderLanguage();
})();
