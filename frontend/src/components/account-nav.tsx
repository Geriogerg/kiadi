"use client";

// Who is signed in, in the header of every page (S19). The browser asks the API when the page
// opens, and again when it comes back into view (lib/session.ts); nothing is shown before it
// knows, so the server's page and the browser's agree. A moderator's header links to the
// moderation, and offers no contribution: an administrator account proposes nothing (S25).
import Link from "next/link";
import { useEffect } from "react";
import { fr } from "@/i18n/fr";
import { refreshSession, useSession, type SessionState } from "@/lib/session";
import { link } from "@/components/styles";

/** The role the API gives the accounts that decide the contributions. */
const MODERATOR = "moderator";

function isModerator(session: SessionState): boolean {
  return session.status === "signed-in" && session.account.roles.includes(MODERATOR);
}

/** "Contribuer", for anyone but a moderator; shown before the browser knows who is signed in. */
export function ContributeNav() {
  const session = useSession();
  if (isModerator(session)) return null;
  return (
    <Link href="/contribuer" className={link}>
      {fr.nav.contribute}
    </Link>
  );
}

export function AccountNav() {
  const session = useSession();
  const unknown = session.status === "unknown";
  useEffect(() => {
    if (unknown) void refreshSession();
  }, [unknown]);

  if (session.status === "unknown") return null;
  if (session.status === "signed-out") {
    return (
      <Link href="/connexion" className={`${link} ml-auto`}>
        {fr.account.nav.signIn}
      </Link>
    );
  }
  const { handle } = session.account;
  return (
    <>
      {isModerator(session) && (
        <Link href="/moderation" className={`${link} ml-auto`}>
          {fr.account.nav.moderation}
        </Link>
      )}
      <Link
        href="/compte"
        className={isModerator(session) ? link : `${link} ml-auto`}
        aria-label={fr.account.nav.accountLabel(handle)}
      >
        {fr.account.nav.account(handle)}
      </Link>
    </>
  );
}
