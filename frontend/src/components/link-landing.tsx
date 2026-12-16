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
  | { kind: "refused"; message: string; next: "/connexion" | "/inscription" | null };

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
      const status = caught instanceof ApiError ? caught.status : 0;
      if (status === 410 || status === 409) forgetToken();
      else sent.current = false; // the link may still be good: it may be pressed again
      setOutcome({
        kind: "refused",
        message:
          status === 410
            ? fr.account.link.gone
            : status === 409
              ? fr.account.link.taken
              : accountRefusal(caught),
        next: status === 410 ? "/connexion" : status === 409 ? "/inscription" : null,
      });
    }
  }

  // On the server the address is not known: the page waits for the browser.
  if (hash === null) return <NoScript />;
  if (outcome.kind === "refused") {
    return (
      <div className="flex flex-col gap-4">
        <p role="alert" className="font-medium">
          {outcome.message}
        </p>
        {outcome.next !== null && (
          <p>
            <Link href={outcome.next} className={link}>
              {outcome.next === "/connexion"
                ? fr.account.link.askAgain
                : fr.account.link.signUpAgain}
            </Link>
          </p>
        )}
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
  return (
    <div className="flex flex-col gap-4">
      <p>{fr.account.link.intro}</p>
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
