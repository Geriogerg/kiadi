import Link from "next/link";
import { button, link } from "@/components/styles";
import { fr } from "@/i18n/fr";

export default function HomePage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-6 py-16">
      <h1 className="text-4xl font-semibold tracking-tight">{fr.app.name}</h1>
      <p className="text-lg">{fr.app.tagline}</p>
      <p>
        <Link href="/recherche" className={`${button} inline-block`}>
          {fr.home.searchLink}
        </Link>
      </p>
      <p>
        <Link href="/methodologie" className={link}>
          {fr.home.methodologyLink}
        </Link>
      </p>
    </main>
  );
}
