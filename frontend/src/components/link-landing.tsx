"use client";

// The page a mailed link opens (S19, ADR-0032, 5). The token is after the "#": it reaches no
// server and no Referer. It is sent only when the button is pressed, once: a mail scanner that
// opens the page, even running its scripts, signs nobody in.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, useSyncExternalStore } from "react";
import { fr } from "@/i18n/fr";
import { ApiError, openSession } from "@/lib/paroles";
import { setSession } from "@/lib/session";
import { accountRefusal } from "@/components/account-common";
import { NoScript } from "@/components/intake";
import { button, link } from "@/components/styles";

type Outcome =
  | { kind: "waiting" }
  | { kind: "sending" }
  // A failure that may pass (no network, a server restarting): the same link may be pressed again.
  | { kind: "failed"; message: string }
  // The link will never open anything: where to go instead.
  | { kind: "refused"; message: string; next: "/connexion" | "/inscription" };

/** What a final refusal says, by status; `null` for a failure that may pass. */
function finalRefusal(status: number): Extract<Outcome, { kind: "refused" }> | null {
  if (status === 410) return { kind: "refused", message: fr.account.link.gone, next: "/connexion" };
  if (status === 409) {
    return { kind: "refused", message: fr.account.link.taken, next: "/inscription" };
  }
  // A token the API cannot read (cut by a mail program): it will never open anything either.
  if (status === 422) {
    return { kind: "refused", message: fr.account.link.noToken, next: "/connexion" };
  }
  return null;
}

// A stable callback: React calls it when the message appears.
function focusOnMount(node: HTMLElement | null): void {
  node?.focus();
}

function onHashChange(changed: () => void): () => void {
  window.addEventListener("hashchange", changed);
  return () => window.removeEventListener("hashchange", changed);
}

/** Take the token out of the address: neither the history nor a copied address keeps it. */
function forgetToken(): void {
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
}

export function LinkLanding() {
  const router = useRouter();
  const hash = useSyncExternalStore(
    onHashChange,
    () => window.location.hash,
    () => null,
  );
  // The token as first read in the browser (the first render of a page the server sent sees no
  // address): it is kept, since the address loses it once it is used.
  const [token, keepToken] = useState<string | null>(null);
  const read = (hash ?? "").replace(/^#/, "") || null;
  if (token === null && read !== null) keepToken(read);
  const sent = useRef(false);
  const [outcome, setOutcome] = useState<Outcome>({ kind: "waiting" });

  async function open() {
    if (token === null || sent.current) return;
    sent.current = true;
    setOutcome({ kind: "sending" });
    try {
      const session = await openSession(token);
      forgetToken();
      setSession(session.account ?? null);
      router.push("/compte");
    } catch (caught) {
      const refused = finalRefusal(caught instanceof ApiError ? caught.status : 0);
      if (refused !== null) {
        forgetToken();
        setOutcome(refused);
      } else {
        sent.current = false; // the link may still be good: it may be pressed again
        setOutcome({ kind: "failed", message: accountRefusal(caught) });
      }
    }
  }

  // On the server the address is not known: the page waits for the browser.
  if (hash === null) return <NoScript />;
  if (outcome.kind === "refused") {
    return (
      <div className="flex flex-col gap-4">
        <p role="alert" tabIndex={-1} ref={focusOnMount} className="font-medium">
          {outcome.message}
        </p>
        <p>
          <Link href={outcome.next} className={link}>
            {outcome.next === "/connexion" ? fr.account.link.askAgain : fr.account.link.signUpAgain}
          </Link>
        </p>
      </div>
    );
  }
  if (token === null) {
    return (
      <div className="flex flex-col gap-4">
        <p>{fr.account.link.noToken}</p>
        <p>
          <Link href="/connexion" className={link}>
            {fr.account.link.askAgain}
          </Link>
        </p>
      </div>
    );
  }
  // The button stays where it is after a failure that may pass: it keeps the keyboard.
  return (
    <div className="flex flex-col gap-4">
      <p>{fr.account.link.intro}</p>
      {outcome.kind === "failed" && (
        <p role="alert" className="font-medium">
          {outcome.message}
        </p>
      )}
      <div>
        <button
          type="button"
          className={button}
          aria-disabled={outcome.kind === "sending"}
          onClick={() => void open()}
        >
          {outcome.kind === "sending" ? fr.account.link.sending : fr.account.link.submit}
        </button>
      </div>
    </div>
  );
}
