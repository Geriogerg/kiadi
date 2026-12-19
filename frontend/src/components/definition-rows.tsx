// What the pages of a contribution show the same way: terms and their values, a source link.
import type { ReactNode } from "react";
import { link } from "@/components/styles";

export function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
      {rows.map(([term, value]) => (
        <div key={term} className="contents">
          <dt className="font-medium">{term}</dt>
          <dd className="[overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A link to a source given by a contributor: it sends no referrer, and no rank. */
export function SourceLink({ url }: { url: string }) {
  return (
    <a href={url} className={link} rel="noopener noreferrer nofollow">
      {url}
    </a>
  );
}
