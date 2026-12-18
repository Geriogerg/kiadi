import type { Metadata } from "next";
import Link from "next/link";
import { AccountPanel } from "@/components/account-panel";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";

// A fixed title: the handle is never in it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.account.page.title,
};

/**
 * "Mon compte" (roadmap S19, ADR-0032): what the site keeps of the account, its export, signing
 * out and deleting it. Read by the browser with the session cookie: the page itself is static.
 */
export default function AccountPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.account.page.title}</h1>
      <p>
        <Link href="/compte/contributions" className={link}>
          {fr.contribution.mine.title}
        </Link>
      </p>
      <AccountPanel />
    </main>
  );
}
