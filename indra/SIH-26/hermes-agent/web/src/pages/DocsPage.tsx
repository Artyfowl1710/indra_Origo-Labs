import { Markdown } from "@/components/Markdown";
import { PluginSlot } from "@/plugins";
import userGuide from "../../../../../../docs/USER_GUIDE.md?raw";
import architectureGuide from "../../../../../../docs/ARCHITECTURE.md?raw";
import securityGuide from "../../../../../../docs/SECURITY_AND_PERMISSIONS.md?raw";
import nexusGuide from "../../../../../../docs/NEXUS_AND_PROOF.md?raw";
import modelsGuide from "../../../../../../docs/LOCAL_MODELS_AND_SETUP.md?raw";
import releaseNotes from "../../../../../../docs/RELEASE_NOTES_SETU.md?raw";

const SECTIONS = [
  { id: "user-guide", label: "User Guide", content: userGuide },
  { id: "architecture", label: "Architecture", content: architectureGuide },
  { id: "security", label: "Security & Turbo", content: securityGuide },
  { id: "nexus", label: "Nexus & Proof", content: nexusGuide },
  { id: "models", label: "Local Models & Setup", content: modelsGuide },
  { id: "release-notes", label: "Release Notes", content: releaseNotes },
] as const;

/** The shipped Indra Setu product manual is available offline, without an external iframe. */
export default function DocsPage() {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-6 sm:p-10">
      <PluginSlot name="docs:top" />
      <article className="indra-guide mx-auto max-w-4xl space-y-6 rounded-2xl border border-border bg-card text-card-foreground p-6 sm:p-10">
        <nav className="flex flex-wrap gap-2 border-b border-border pb-4" aria-label="Documentation sections">
          {SECTIONS.map((s) => (
            <a
              key={s.id}
              href={`#${s.id}`}
              className="rounded-md border border-border bg-muted/50 px-2.5 py-1 text-xs font-semibold hover:bg-muted"
            >
              {s.label}
            </a>
          ))}
        </nav>
        {SECTIONS.map((s, idx) => (
          <section
            key={s.id}
            id={s.id}
            className={idx === 0 ? "scroll-mt-24" : "scroll-mt-24 border-t border-border pt-6"}
          >
            <Markdown content={s.content} />
          </section>
        ))}
      </article>
      <PluginSlot name="docs:bottom" />
    </div>
  );
}
