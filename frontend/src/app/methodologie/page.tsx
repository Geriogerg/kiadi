import type { Metadata } from "next";
import Link from "next/link";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.methodology.title,
};

export default function MethodologyPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.methodology.title}</h1>
      <p>{fr.methodology.placeholder}</p>
      <p>
        <Link href="/" className="underline underline-offset-4">
          {fr.methodology.backHome}
        </Link>
      </p>
    </main>
  );
}
