import { useEffect, useState } from "react";
import { api } from "./api";

export type SlashCommand = { name: string; description: string; usage: string };
export type CommandResolution =
  | { kind: "text"; text: string }
  | { kind: "prompt"; text: string }
  | { kind: "builtin"; name: string }
  | { kind: "unknown"; name: string };

export function useSlashCommands(connected: boolean, editing: boolean) {
  const [commands, setCommands] = useState<SlashCommand[]>([]);
  useEffect(() => {
    if (!connected || !editing) return;
    const controller = new AbortController();
    void api<SlashCommand[]>("/api/commands", { signal: controller.signal })
      .then(setCommands).catch(() => undefined);
    return () => controller.abort();
  }, [connected, editing]);
  return commands;
}

export function resolveSlashCommand(text: string, signal: AbortSignal) {
  return api<CommandResolution>("/api/commands/resolve", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }), signal,
  });
}
