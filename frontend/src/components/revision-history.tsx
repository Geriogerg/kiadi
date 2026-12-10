import { fr } from "@/i18n/fr";
import { formatDay, formatSpoken } from "@/lib/format";
import type { Revision } from "@/lib/paroles";
import { muted } from "@/components/styles";

type Change = Revision["changes"][number];

/** Who made a version: an import bot, a person, or the moderation, which names no one. */
function author({ handle, kind }: Revision["author"]): string {
  if (kind === "moderation" || handle === null) return fr.history.author.moderation;
  return fr.history.author[kind](handle);
}

/** A changed value as the page writes it elsewhere: a date in words, a level by its label. */
function shown(field: Change["field"], value: string | null): string {
  if (field === "spoken_date") return formatSpoken(value);
  if (field === "verification_level" && value !== null && value in fr.passage.verification) {
    return fr.passage.verification[value as keyof typeof fr.passage.verification];
  }
  return value ?? "";
}

function TextDiff({ runs }: { runs: NonNullable<Revision["text_diff"]> }) {
  return (
    <div role="group" aria-label={fr.history.textChanged}>
      <p className={muted}>{fr.history.textChanged}</p>
      <p className="mt-1 border-l-2 border-border pl-3 text-sm [overflow-wrap:anywhere]">
        {runs.map((run, index) => {
          if (run.op === "equal") return <span key={index}>{run.text}</span>;
          // The words "ajouté" and "supprimé" are read aloud; colour alone would not say it.
          const Tag = run.op === "insert" ? "ins" : "del";
          const said = run.op === "insert" ? fr.history.inserted : fr.history.deleted;
          return (
            <Tag key={index} className="diff">
              <span className="sr-only">
                {said}
                {fr.colon}
              </span>
              {run.text}
            </Tag>
          );
        })}
      </p>
    </div>
  );
}

function Version({ revision }: { revision: Revision }) {
  return (
    <li className="flex flex-col gap-2 border-l-4 border-border pl-4">
      <p>
        <strong className="font-medium">{fr.history.version(revision.revision)}</strong>
        {fr.separator}
        {revision.created ? fr.history.created : fr.history.changed}
        {fr.separator}
        <time dateTime={revision.created_at}>{formatDay(revision.created_at)}</time>
        {fr.separator}
        {author(revision.author)}
      </p>
      <p className="text-sm">
        {fr.history.reason}
        {fr.colon}
        {/* The reason as it was recorded, in the words of whoever made the change. */}
        <q className="[overflow-wrap:anywhere]">{revision.reason}</q>
      </p>
      {revision.text_diff !== null && <TextDiff runs={revision.text_diff} />}
      {revision.changes.length > 0 && (
        <div className="flex flex-col gap-1 text-sm">
          {revision.changes.map((change) => (
            <p key={change.field}>
              {fr.history.fields[change.field]}
              {fr.colon}
              {shown(change.field, change.old)}
              {fr.history.arrow}
              {shown(change.field, change.new)}
            </p>
          ))}
        </div>
      )}
      {revision.technical && <p className={muted}>{fr.history.technical}</p>}
      {revision.withheld && <p className={muted}>{fr.history.withheld}</p>}
    </li>
  );
}

/**
 * Every version of a statement, newest first: who wrote it, why, and what it changed in the
 * words, the date or the verification level (roadmap S13). Nothing is corrected silently.
 */
export function RevisionHistory({ revisions }: { revisions: Revision[] }) {
  return (
    <ol reversed className="flex list-none flex-col gap-5">
      {revisions.map((revision) => (
        <Version key={revision.revision} revision={revision} />
      ))}
    </ol>
  );
}
