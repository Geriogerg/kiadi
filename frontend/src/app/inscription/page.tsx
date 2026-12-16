import type { Metadata } from "next";
import Link from "next/link";
import { SignUpForm } from "@/components/sign-up-form";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { termsVersion } from "@/lib/terms";

// A fixed title: nothing typed goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.account.signUp.title,
};

/**
 * "Créer un compte" (roadmap S19, ADR-0032). The version of the CGU is read from the document
 * this build shows: a sign-up accepts the text the person could read.
 */
export default function SignUpPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.account.signUp.title}</h1>
      <p>{fr.account.signUp.intro}</p>
      <SignUpForm termsVersion={termsVersion()} />
      <p>
        <Link href="/connexion" className={link}>
          {fr.account.signUp.signInInstead}
        </Link>
      </p>
    </main>
  );
}
