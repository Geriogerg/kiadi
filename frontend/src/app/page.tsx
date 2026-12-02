import Link from "next/link";
import { fr } from "@/i18n/fr";

export default function HomePage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-6 py-16">
      <h1 className="text-4xl font-semibold tracking-tight">{fr.app.name}</h1>
      <p className="text-lg">{fr.app.tagline}</p>
      <p>
        <Link href="/methodologie" className="underline underline-offset-4">
          {fr.home.methodologyLink}
        </Link>
      </p>
    </main>
  );
}
