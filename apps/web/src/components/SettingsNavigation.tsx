import { ArrowLeft, Brain, BookOpen, Plug, Settings, Search, Database } from "lucide-react";
import { Link } from "react-router";

export default function SettingsNavigation({
  onBack,
  tab,
}: {
  onBack: () => void;
  tab: string;
}) {
  return (
    <nav className="settings-navigation" aria-label="设置分类">
      <button className="settings-back" onClick={onBack}>
        <ArrowLeft size={16} />
        返回
      </button>
      {[
        ["/settings", "长期记忆", Brain],
        ["/settings/skills", "Skills", BookOpen],
        ["/settings/mcp", "MCP", Plug],
        ...(import.meta.env.MODE === "desktop" ? [["/settings/desktop", "模型供应商", Settings],
          ["/settings/desktop/search", "联网搜索", Search], ["/settings/desktop/embedding", "向量服务", Database]] : []),
      ].map(([href, label, Icon]) => {
        const Component = Icon as typeof Brain;
        return (
          <Link
            key={String(href)}
            to={String(href)}
            aria-current={tab === href ? "page" : undefined}
          >
            <Component size={17} />
            {String(label)}
          </Link>
        );
      })}
    </nav>
  );
}
