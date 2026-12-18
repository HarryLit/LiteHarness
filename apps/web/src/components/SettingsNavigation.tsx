import { ArrowLeft, Brain, BookOpen, Plug } from "lucide-react";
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
