"use client";

// Who is signed in, in the header of every page (S19). The browser asks the API when the page
// opens, and again when it comes back into view (lib/session.ts); nothing is shown before it
// knows, so the server's page and the browser's agree.
import Link from "next/link";
import { useEffect } from "react";
import { fr } from "@/i18n/fr";
import { refreshSession, useSession } from "@/lib/session";
import { link } from "@/components/styles";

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
    <Link
      href="/compte"
      className={`${link} ml-auto`}
      aria-label={fr.account.nav.accountLabel(handle)}
    >
      {fr.account.nav.account(handle)}
    </Link>
  );
}
