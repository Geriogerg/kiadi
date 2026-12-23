"use client";

// "Importer un jeu" (roadmap S37, ADR-0037): an importer sends a file of entries under one
// licence. The browser never reads the file: its bytes go as they are, and the API reads them as
// the command line does. One error refuses the whole file; the report says each one in words.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import {
  acceptTerms,
  ApiError,
  uploadBatch,
  type EntryErrorCode,
  type Licence,
} from "@/lib/paroles";
import { setSession, useSession } from "@/lib/session";
import { IMPORTER_ROLE } from "@/components/account-common";
import { asksForTerms, SignedInOnly, TermsBox } from "@/components/contribution-common";
import { focusControl } from "@/components/intake";
import { button, control, link, muted, panel } from "@/components/styles";

const { importer: words } = fr;
const LICENCES: Record<Licence, string> = fr.contribution.batch.licences;
const CODES: Record<EntryErrorCode, string> = words.report.codes;
const CUT: EntryErrorCode = "too_many_errors";
// The API's limits (settings: import_upload_max_bytes, import_max_entries); the API has the
// last word: a larger file is refused before it is sent, to spare the wait.
const MEGABYTES = 4;
export const IMPORT_MAX_BYTES = MEGABYTES * 1024 * 1024;
const MAX_LINES = 5000;

type Field = "licence" | "declaration" | "file" | "terms";
type Failure = { field: Field | null; message: string };
type Issue = { where: string; why: string };
type Report = { issues: Issue[]; cut: boolean };

function isCode(type: string): type is EntryErrorCode {
  return Object.hasOwn(CODES, type);
}

/** Where an issue of the report is: the file, a line, or a field of a line. */
function where(loc: (string | number)[]): string {
  const [, line, ...field] = loc;
  if (typeof line !== "number") return words.report.whole;
  return field.length === 0 ? words.report.line(line) : words.report.field(line, field.join("."));
}

/** The report of a refused file, in words; a code this build does not know says the rule. */
function reportOf(error: ApiError): Report | null {
  if (error.status !== 422 || !error.problem?.errors) return null;
  const issues = error.problem.errors.filter((issue) => issue.type !== CUT);
  return {
    issues: issues.map((issue) => ({
      where: where(issue.loc),
      why: isCode(issue.type) ? CODES[issue.type] : words.report.other,
    })),
    cut: issues.length < error.problem.errors.length,
  };
}

/** Why the file was not taken, when it is not refused line by line. */
function notTaken(error: unknown): string {
  if (!(error instanceof ApiError)) return words.errors.other;
  if (error.status === 413) return words.errors.tooLarge(MEGABYTES);
  if (error.status === 429) return words.errors.limited(Math.ceil((error.retryAfterS ?? 60) / 60));
  if (error.status === 403) return words.errors.notAnImporter;
  if (error.status === 503) return words.errors.unavailable;
  return words.errors.other;
}

function Form({ termsVersion }: { termsVersion: string }) {
  const id = useId();
  const router = useRouter();
  const [licence, setLicence] = useState<Licence | "">("");
  const [declared, setDeclared] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [needTerms, setNeedTerms] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const focusNext = useRef<string | null>(null);
  // An answer that comes once the page is closed opens nothing (and sends nothing again).
  const open = useRef(true);
  const sendingNow = useRef(false);
  const controls: Record<Field, string> = {
    licence: `${id}-licence`,
    declaration: `${id}-declaration`,
    file: `${id}-file`,
    terms: `${id}-terms`,
  };
  const errorId = `${id}-error`;
  const reportId = `${id}-report`;

  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);

  useEffect(() => {
    if (focusNext.current === null) return;
    focusControl(focusNext.current);
    focusNext.current = null;
  });

  function refuse(failure: Failure): void {
    setError(failure);
    setReport(null);
    if (failure.field !== null) focusNext.current = controls[failure.field];
  }

  function lacking(): Failure | null {
    if (licence === "") return { field: "licence", message: words.errors.licence };
    if (!declared) return { field: "declaration", message: words.errors.declaration };
    if (file === null) return { field: "file", message: words.errors.file };
    if (file.size > IMPORT_MAX_BYTES) {
      return { field: "file", message: words.errors.tooLarge(MEGABYTES) };
    }
    if (needTerms && !accepted) {
      return { field: "terms", message: fr.contribution.wizard.terms.required };
    }
    return null;
  }

  function failed(caught: unknown): void {
    const refused = caught instanceof ApiError ? reportOf(caught) : null;
    if (refused !== null) {
      setError(null);
      setReport(refused);
      focusNext.current = `${reportId}-title`;
    } else if (caught instanceof ApiError && caught.status === 401) {
      setSession(null);
    } else if (asksForTerms(caught)) {
      setNeedTerms(true);
      setError(null);
      setReport(null);
      focusNext.current = `${id}-terms-title`;
    } else {
      refuse({ field: null, message: notTaken(caught) });
    }
  }

  async function submit(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (sendingNow.current) return;
    const missing = lacking();
    if (missing !== null || file === null || licence === "") {
      if (missing !== null) refuse(missing);
      return;
    }
    sendingNow.current = true;
    setSending(true);
    setError(null);
    try {
      if (needTerms) {
        try {
          await acceptTerms(termsVersion);
        } catch (caught) {
          if (caught instanceof ApiError && caught.status === 409) {
            sendingNow.current = false;
            if (open.current) {
              setSending(false);
              refuse({ field: "terms", message: fr.contribution.wizard.terms.stale });
            }
            return;
          }
          throw caught;
        }
        if (open.current) setNeedTerms(false);
      }
      const batch = await uploadBatch(file, licence);
      if (!open.current) return;
      // The button stays off while the batch's page opens: a second press would send it again.
      router.push(`/compte/contributions/${batch.id}`);
      return;
    } catch (caught) {
      if (open.current) failed(caught);
    }
    sendingNow.current = false;
    if (open.current) setSending(false);
  }

  const errorOn = (field: Field) => error?.field === field;
  const describes = (field: Field, hint?: string) =>
    [hint, errorOn(field) ? errorId : undefined].filter(Boolean).join(" ") || undefined;
  const fieldError = (field: Field) =>
    errorOn(field) &&
    error !== null && (
      <p id={errorId} role="alert" className="font-medium">
        {error.message}
      </p>
    );

  return (
    <form onSubmit={(event) => void submit(event)} noValidate className="flex flex-col gap-6">
      <p className={muted}>{words.required}</p>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.licence} className="font-medium">
          {words.licenceLabel}
        </label>
        <p id={`${id}-licence-hint`} className={muted}>
          {words.licenceHint}
        </p>
        <select
          id={controls.licence}
          className={control}
          aria-describedby={describes("licence", `${id}-licence-hint`)}
          aria-invalid={errorOn("licence") || undefined}
          value={licence}
          onChange={(event) => setLicence(event.target.value as Licence | "")}
        >
          <option value="">{words.licenceChoose}</option>
          {(Object.keys(LICENCES) as Licence[]).map((value) => (
            <option key={value} value={value}>
              {LICENCES[value]}
            </option>
          ))}
        </select>
        {fieldError("licence")}
      </div>
      <div className="flex flex-col gap-1">
        <label className="flex items-start gap-2">
          <input
            id={controls.declaration}
            type="checkbox"
            className="mt-1"
            aria-describedby={describes("declaration")}
            aria-invalid={errorOn("declaration") || undefined}
            checked={declared}
            onChange={(event) => setDeclared(event.target.checked)}
          />
          {words.declaration}
        </label>
        {fieldError("declaration")}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={controls.file} className="font-medium">
          {words.fileLabel}
        </label>
        <p id={`${id}-file-hint`} className={muted}>
          {words.fileHint(MEGABYTES, MAX_LINES)}
        </p>
        <input
          id={controls.file}
          type="file"
          accept=".jsonl,.ndjson,application/x-ndjson"
          aria-describedby={describes("file", `${id}-file-hint`)}
          aria-invalid={errorOn("file") || undefined}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
        {fieldError("file")}
      </div>
      {needTerms && (
        <TermsBox
          titleId={`${id}-terms-title`}
          level={2}
          checkboxId={controls.terms}
          accepted={accepted}
          onChange={setAccepted}
          error={
            errorOn("terms") && error !== null ? { id: errorId, message: error.message } : null
          }
        />
      )}
      {error !== null && error.field === null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      {report !== null && (
        <section aria-labelledby={`${reportId}-title`} className={`${panel} flex flex-col gap-3`}>
          <h2 id={`${reportId}-title`} tabIndex={-1} className="text-xl font-semibold">
            {words.report.title}
          </h2>
          <p>{words.report.intro(report.issues.length)}</p>
          <ul aria-labelledby={`${reportId}-title`} className="flex list-disc flex-col gap-1 pl-6">
            {report.issues.map((issue, index) => (
              <li key={index}>
                <span className="font-medium">{issue.where}</span>
                {fr.separator}
                {issue.why}
              </li>
            ))}
          </ul>
          {report.cut && <p className={muted}>{CODES[CUT]}</p>}
        </section>
      )}
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? words.sending : words.submit}
        </button>
      </div>
    </form>
  );
}

/** What an account without the role is told, before it chooses a file. */
function NotAnImporter() {
  return (
    <div className="flex flex-col gap-4">
      <p>{words.notAnImporter}</p>
      <p>
        <Link href="/contribuer" className={link}>
          {words.contributeLink}
        </Link>
      </p>
    </div>
  );
}

function ImporterOnly({ termsVersion }: { termsVersion: string }) {
  const session = useSession();
  const importer = session.status === "signed-in" && session.account.roles.includes(IMPORTER_ROLE);
  // Once shown, the form stays as filled: the session's notice above it says to sign in again.
  const [shown, setShown] = useState(false);
  if (importer && !shown) setShown(true);
  return shown ? <Form termsVersion={termsVersion} /> : <NotAnImporter />;
}

/** Send a file of entries; `termsVersion` is the version of the CGU of this build. */
export function ImportForm({ termsVersion }: { termsVersion: string }) {
  return (
    <SignedInOnly signedOut={words.signedOut}>
      <ImporterOnly termsVersion={termsVersion} />
    </SignedInOnly>
  );
}
