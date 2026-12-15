import { Markdown } from "@/components/Markdown";
import { PluginSlot } from "@/plugins";
import guide from "../../../../../../docs/WORKSPACE_UPGRADE.md?raw";
import phoneGuide from "../../../../../../docs/PHONE_CONTROL.md?raw";

/** The shipped product manual is available offline, without an external iframe. */
export default function DocsPage() {
  return <div className="min-h-0 flex-1 overflow-y-auto p-6 sm:p-10">
    <PluginSlot name="docs:top" />
    <article className="indra-guide mx-auto max-w-4xl space-y-6 rounded-2xl border border-border bg-card text-card-foreground p-6 sm:p-10">
      <Markdown content={guide} />
      <section id="phone-control" className="scroll-mt-24 border-t border-border pt-6">
        <Markdown content={phoneGuide} />
      </section>
    </article>
    <PluginSlot name="docs:bottom" />
  </div>;
}
