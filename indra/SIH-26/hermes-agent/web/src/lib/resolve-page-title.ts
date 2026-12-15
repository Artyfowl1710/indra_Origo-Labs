import type { Translations } from "@/i18n/types";

const BUILTIN: Record<string, keyof Translations["app"]["nav"]> = {
  "/chat": "chat",
  "/sessions": "sessions",
  "/analytics": "analytics",
  "/models": "models",


  "/skills": "skills",

  "/profiles": "profiles",

  "/env": "keys",
  "/docs": "documentation",
};

// Built-in routes without an i18n nav key. Keep these in sync with the
// sidebar labels in App.tsx — the naive capitalize fallback below mangles
// initialisms ("/mcp" → "Mcp") and can't match multi-word labels.
const BUILTIN_LITERAL: Record<string, string> = {
  "/logs": "Audit",
  "/cron": "Automations",
  "/plugins": "Extensions",
  "/config": "Settings",
  "/files": "Knowledge",
  "/mcp": "Tool connectors",
  "/channels": "Integrations",
  "/webhooks": "Event hooks",
  "/pairing": "Pairing",
  "/system": "Runtime",
  "/auto-routing": "Auto Routing",
  "/sandbox": "Sandbox",
  "/overview": "Overview",
  "/profiles/new": "New profile",
  "/guide": "Documentation",
};

export function resolvePageTitle(
  pathname: string,
  t: Translations,
  pluginTabs: { path: string; label: string }[],
): string {
  const normalized = pathname.replace(/\/$/, "") || "/";
  if (normalized === "/") {
    return t.app.nav.sessions;
  }
  const plugin = pluginTabs.find((p) => p.path === normalized);
  if (plugin) {
    return plugin.label;
  }
  const key = BUILTIN[normalized];
  if (key) {
    return t.app.nav[key];
  }
  const literal = BUILTIN_LITERAL[normalized];
  if (literal) {
    return literal;
  }
  // Derive title from pathname: "/profiles" → "Profiles"
  const segment = normalized.slice(1);
  if (segment) {
    return segment.charAt(0).toUpperCase() + segment.slice(1);
  }
  return t.app.webUi;
}

const PAGE_DESCRIPTIONS: Record<string, string> = {
  "/nexus": "Review cloud runs and verify outputs.",
  "/peers": "Connect Indra workspaces and manage collaboration.",
  "/permissions": "Control when Indra asks before running a tool.",
  "/sessions": "Reopen conversations and review their activity.",
  "/files": "Browse workspace files and upload source material.",
  "/analytics": "Review activity and usage across sessions.",
  "/models": "Choose models, assign specialist roles, and review usage.",
  "/auto-routing": "Review model assignments for specialist tasks.",
  "/sandbox": "Choose where Indra runs commands and tools.",
  "/logs": "Filter operational events and inspect their details.",
  "/system": "Monitor host and gateway health.",
  "/skills": "Browse, inspect, and activate agent skills.",
  "/cron": "Schedule and manage recurring tasks.",
  "/plugins": "Manage dashboard extensions.",
  "/mcp": "Connect and manage external tools.",
  "/channels": "Connect messaging services such as Telegram and Discord.",
  "/webhooks": "Manage incoming event hooks.",
  "/pairing": "Review pairing requests and manage connected devices.",
  "/profiles": "Manage separate configurations and workspaces.",
  "/profiles/new": "Configure a new Indra profile.",
  "/config": "Manage workspace preferences and security settings.",
  "/env": "Manage provider API keys and credentials.",
  "/docs": "Browse the Indra documentation.",
  "/guide": "Browse the Indra documentation.",
};

export function resolvePageDescription(pathname: string): string | undefined {
  return PAGE_DESCRIPTIONS[pathname.replace(/\/$/, "")];
}
