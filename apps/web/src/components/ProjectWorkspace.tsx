import { ChevronDown, FolderOpen } from "lucide-react";
import { Select } from "antd";
import type { Project } from "../api";

export default function ProjectWorkspace({ projects, projectId, locked, disabled, onChange }: {
  projects: Project[]; projectId: string | null; locked: boolean; disabled: boolean;
  onChange: (id: string | null) => void;
}) {
  return <div className="project-workspace">
      <Select aria-label="对话项目" value={projectId ?? "default"} disabled={disabled || locked} popupMatchSelectWidth={148}
        onChange={(value) => onChange(value)} variant="borderless" size="small" className="conversation-project-select"
        prefix={<FolderOpen size={14} aria-hidden="true" />}
        suffix={locked ? <></> : <ChevronDown size={13} />}
        styles={{input:{outline:"none", boxShadow:"none"}}}
        getPopupContainer={(trigger) => trigger.closest("dialog") ?? document.body}
        options={projects.map((p) => ({value:p.id, label:p.name, title:""}))} />
  </div>;
}
