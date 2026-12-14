import { useContext, type ReactNode } from "react";
import { PageHeaderContext } from "@/contexts/page-header-context";

type StitchPageMastheadProps = {
  section?: string;
  title: string;
  description: string;
  meta?: ReactNode;
  actions?: ReactNode;
};

export function StitchPageMasthead({
  section,
  title,
  description,
  meta,
  actions,
}: StitchPageMastheadProps) {
  const header = useContext(PageHeaderContext);
  return (
    <section className="stitch-masthead">
      <div className="stitch-masthead__copy">
        {section && <p className="stitch-eyebrow">INDRA / {section}</p>}
        <h1>{title}</h1>
        <p className="stitch-masthead__description">{description}</p>
        {meta ? <div className="stitch-masthead__meta">{meta}</div> : null}
      </div>
      {actions || header?.end ? (
        <div className="stitch-masthead__actions flex min-w-0 flex-wrap items-center gap-2">
          {actions}
          {header?.end}
        </div>
      ) : null}
      {header?.afterTitle ? (
        <div className="stitch-masthead__filters min-w-0 overflow-x-auto">
          {header.afterTitle}
        </div>
      ) : null}
    </section>
  );
}
