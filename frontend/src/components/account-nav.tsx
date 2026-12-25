"use client";

// Who is signed in, in the header of every page (S19). The browser asks the API when the page
// opens, and again when it comes back into view (lib/session.ts); nothing is shown before it
// knows, so the server's page and the browser's agree. A moderator's header links to the
// moderation, and offers no contribution: an administrator account proposes nothing (S25).
import Link from "next/link";
import { useEffect } from "react";
import { fr } from "@/i18n/fr";
import { refreshSession, useSession, type SessionState } from "@/lib/session";
import { IMPORTER_ROLE, MODERATOR_ROLE } from "@/components/account-common";
import { navLink } from "@/components/styles";

function isModerator(session: SessionState): boolean {
  return session.status === "signed-in" && session.account.roles.includes(MODERATOR_ROLE);
}

function isImporter(session: SessionState): boolean {
  return session.status === "signed-in" && session.account.roles.includes(IMPORTER_ROLE);
}

/**
 * "Contribuer", for anyone but a moderator; shown before the browser knows who is signed in.
 * An importer is also offered to send a file of entries (S37).
 */
export function ContributeNav() {
  const session = useSession();
  if (isModerator(session)) return null;
  return (
    <>
      <Link href="/contribuer" className={navLink}>
        {fr.nav.contribute}
      </Link>
      {isImporter(session) && (
        <Link href="/importer" className={navLink}>
          {fr.nav.importBatch}
        </Link>
      )}
    </>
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
      <Link href="/connexion" className={`${navLink} ml-auto`}>
        {fr.account.nav.signIn}
      </Link>
    );
  }
  const { handle } = session.account;
  return (
    <>
      {isModerator(session) && (
        <Link href="/moderation" className={`${navLink} ml-auto`}>
          {fr.account.nav.moderation}
        </Link>
      )}
      <Link
        href="/compte"
        className={isModerator(session) ? navLink : `${navLink} ml-auto`}
        aria-label={fr.account.nav.accountLabel(handle)}
      >
        {fr.account.nav.account(handle)}
      </Link>
    </>
  );
}
