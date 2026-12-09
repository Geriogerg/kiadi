import type { Metadata } from "next";
import Link from "next/link";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.reply.title,
};

/** Where "Droit de réponse" leads until the request form exists (roadmap S15). */
export default function ReplyPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.reply.title}</h1>
      <p>{fr.reply.placeholder}</p>
      <p>
        <Link href="/recherche" className={link}>
          {fr.reply.back}
        </Link>
      </p>
    </main>
  );
}
