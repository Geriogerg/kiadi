"use client";

// "Mon compte" (S19): what the account holds, its export, signing out, whether its profile is
// public (S25), and its deletion once its handle is typed again. Read in the browser: the session cookie never reaches the server
// that renders the site.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { fr } from "@/i18n/fr";
import { formatDay, formatSpoken } from "@/lib/format";
import {
  ApiError,
  deleteAccount,
  exportAccount,
  getAccount,
  logout,
  setPublicProfile,
  type AccountDetails,
} from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { cleanHandle, HANDLE_MAX_CHARS, MODERATOR_ROLE } from "@/components/account-common";
import { contributorHref } from "@/components/contributor-profile";
import { focusControl, NoScript, useInBrowser } from "@/components/intake";
import { button, control, link, muted, panel, quietButton } from "@/components/styles";

type State =
  | { kind: "loading" }
  | { kind: "signed-out" }
  | { kind: "failed"; message: string }
  | { kind: "ready"; account: AccountDetails }
  | { kind: "deleted" };

type Action = "export" | "logout" | "profile" | "delete";
/** Where a failure is shown: under the buttons, with the typed handle, with the profile's box. */
type Place = "actions" | "confirm" | "profile";

function failure(error: unknown): State {
  if (error instanceof ApiError && error.status === 401) return { kind: "signed-out" };
  const unavailable = error instanceof ApiError && error.status === 503;
  return {
    kind: "failed",
    message: unavailable ? fr.account.page.errors.unavailable : fr.account.page.errors.other,
  };
}

// A stable callback: React calls it when the view that takes the place of the account appears.
function focusOnMount(node: HTMLElement | null): void {
  node?.focus();
}

// How long the address of a saved file stays valid: WebKit can fail a download whose blob
// address was let go before the download started.
const SAVED_FILE_LIFETIME_MS = 60_000;

/** Save a file the browser holds, under ``name``. */
function save(file: Blob, name: string): void {
  const url = URL.createObjectURL(file);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.hidden = true;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), SAVED_FILE_LIFETIME_MS);
}

function Details({ account }: { account: AccountDetails }) {
  const id = useId();
  const rows: [string, string][] = [
    [fr.account.page.handle, `@${account.handle}`],
    [fr.account.page.email, account.email ?? ""],
    [fr.account.page.createdAt, formatDay(account.created_at)],
  ];
  if (account.terms_version !== null) {
    rows.push([
      fr.account.page.terms,
      fr.account.page.termsVersion(formatSpoken(account.terms_version)),
    ]);
  }
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
      {rows.map(([term, value], index) => (
        <div key={term} className="contents">
          <dt id={`${id}-${index}`} className="font-medium">
            {term}
          </dt>
          <dd aria-labelledby={`${id}-${index}`} className="[overflow-wrap:anywhere]">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function AccountPanel() {
  const id = useId();
  const inBrowser = useInBrowser();
  const router = useRouter();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [busy, setBusy] = useState<Action | null>(null);
  const [typed, setTyped] = useState("");
  // A failure of an action, shown where it was asked: the refusal of the typed handle with its
  // field, a failed change of the profile with its box.
  const [error, setError] = useState<{ message: string; at: Place } | null>(null);
  // What the last change of the profile did.
  const [profileNotice, setProfileNotice] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    getAccount().then(
      (account) => {
        if (!current) return;
        setState({ kind: "ready", account });
        // The header learns it too, if it did not know yet.
        setSession({ handle: account.handle, roles: account.roles });
      },
      (caught: unknown) => {
        if (!current) return;
        const next = failure(caught);
        if (next.kind === "signed-out") setSession(null);
        setState(next);
      },
    );
    return () => {
      current = false;
    };
  }, []);

  async function act(what: Action, run: () => Promise<void>) {
    if (busy !== null) return;
    setBusy(what);
    setError(null);
    setProfileNotice(null);
    try {
      await run();
    } catch (caught) {
      const next = failure(caught);
      if (next.kind === "signed-out") {
        setSession(null);
        setState(next);
      } else if (next.kind === "failed") {
        setError({ message: next.message, at: what === "profile" ? "profile" : "actions" });
      }
    } finally {
      setBusy(null);
    }
  }

  // Read in the browser: without a script, the page says it needs one.
  if (!inBrowser) return <NoScript />;
  if (state.kind === "loading") return <p className={muted}>{fr.account.page.loading}</p>;
  if (state.kind === "failed") return <p role="alert">{state.message}</p>;
  if (state.kind === "signed-out") {
    return (
      <div className="flex flex-col gap-4">
        <p role="status" tabIndex={-1} ref={focusOnMount}>
          {fr.account.page.signedOut}
        </p>
        <p>
          <Link href="/connexion" className={link}>
            {fr.account.nav.signIn}
          </Link>
        </p>
      </div>
    );
  }
  if (state.kind === "deleted") {
    return (
      <div className="flex flex-col gap-4">
        <p role="status" tabIndex={-1} ref={focusOnMount}>
          {fr.account.page.deletion.done}
        </p>
        <Link href="/" className={link}>
          {fr.account.page.backHome}
        </Link>
      </div>
    );
  }
  const { account } = state;
  const confirmed = cleanHandle(typed) === account.handle;
  return (
    <div className="flex flex-col gap-8">
      <Details account={account} />
      <div className="flex flex-col gap-2">
        <p className={muted}>{fr.account.page.exportHint}</p>
        <div className="flex flex-wrap gap-4">
          <button
            type="button"
            className={quietButton}
            aria-disabled={busy !== null}
            onClick={() =>
              void act("export", async () =>
                save(await exportAccount(), fr.account.page.exportFile),
              )
            }
          >
            {busy === "export" ? fr.account.page.exporting : fr.account.page.export}
          </button>
          <button
            type="button"
            className={quietButton}
            aria-disabled={busy !== null}
            onClick={() =>
              void act("logout", async () => {
                await logout();
                setSession(null);
                router.push("/");
              })
            }
          >
            {fr.account.page.logout}
          </button>
        </div>
      </div>
      {error?.at === "actions" && (
        <p role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      {!account.roles.includes(MODERATOR_ROLE) && (
        <section aria-labelledby={`${id}-profile`} className="flex flex-col gap-3">
          <h2 id={`${id}-profile`} className="text-xl font-semibold">
            {fr.account.page.profile.title}
          </h2>
          <p>{fr.account.page.profile.explanation}</p>
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-1"
              checked={account.public_profile}
              aria-disabled={busy !== null}
              aria-describedby={error?.at === "profile" ? `${id}-profile-error` : undefined}
              onChange={(event) => {
                const shown = event.target.checked;
                void act("profile", async () => {
                  await setPublicProfile(shown);
                  setState({ kind: "ready", account: { ...account, public_profile: shown } });
                  setProfileNotice(
                    shown ? fr.account.page.profile.shown : fr.account.page.profile.hidden,
                  );
                });
              }}
            />
            <span className="font-medium">{fr.account.page.profile.label}</span>
          </label>
          <p aria-live="polite" className={muted}>
            {busy === "profile" ? fr.account.page.profile.saving : profileNotice}
          </p>
          {error?.at === "profile" && (
            <p id={`${id}-profile-error`} role="alert" className="font-medium">
              {error.message}
            </p>
          )}
          {account.public_profile && (
            <p>
              <Link href={contributorHref(account.handle)} className={link}>
                {fr.account.page.profile.see}
              </Link>
            </p>
          )}
        </section>
      )}
      <section aria-labelledby={`${id}-deletion`} className={`${panel} flex flex-col gap-3`}>
        <h2 id={`${id}-deletion`} className="text-xl font-semibold">
          {fr.account.page.deletion.title}
        </h2>
        <p>{fr.account.page.deletion.explanation}</p>
        <label htmlFor={`${id}-confirm`} className="font-medium">
          {fr.account.page.deletion.confirmLabel}
        </label>
        <input
          id={`${id}-confirm`}
          type="text"
          className={control}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={HANDLE_MAX_CHARS + 4}
          aria-invalid={error?.at === "confirm" ? true : undefined}
          aria-describedby={error?.at === "confirm" ? `${id}-confirm-error` : undefined}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
        {error?.at === "confirm" && (
          <p id={`${id}-confirm-error`} role="alert" className="font-medium">
            {error.message}
          </p>
        )}
        <div>
          <button
            type="button"
            className={button}
            aria-disabled={!confirmed || busy !== null}
            onClick={() => {
              if (!confirmed) {
                setError({ message: fr.account.page.errors.mismatch, at: "confirm" });
                focusControl(`${id}-confirm`);
                return;
              }
              void act("delete", async () => {
                await deleteAccount(cleanHandle(typed));
                setSession(null);
                setState({ kind: "deleted" });
              });
            }}
          >
            {busy === "delete"
              ? fr.account.page.deletion.deleting
              : fr.account.page.deletion.submit}
          </button>
        </div>
      </section>
    </div>
  );
}
