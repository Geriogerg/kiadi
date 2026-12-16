import type { Metadata } from "next";
import { LoginForm } from "@/components/login-form";
import { fr } from "@/i18n/fr";

// A fixed title: nothing typed goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.account.login.title,
};

/** "Se connecter": a sign-in link is mailed (roadmap S19, ADR-0032). */
export default function LoginPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.account.login.title}</h1>
      <p>{fr.account.login.intro}</p>
      <LoginForm />
    </main>
  );
}
