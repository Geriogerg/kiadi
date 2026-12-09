import type { Metadata } from "next";
import Link from "next/link";
import { ReplyForm } from "@/components/reply-form";
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";

// A fixed title: nothing of the statement goes into it. Not indexed (root layout).
export const metadata: Metadata = {
  title: fr.reply.title,
};

/**
 * "Droit de réponse": the request form (roadmap S15). The statement it is about comes from the
 * address (`?parole=<id>`, from the page of the statement), read by the form in the browser:
 * the page itself is static.
 */
export default function ReplyPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.reply.title}</h1>
      <p>{fr.reply.intro}</p>
      <ul className="flex list-none flex-col gap-1">
        <li>
          <Link href="/cgu#droit-de-reponse" className={link}>
            {fr.reply.procedure}
          </Link>
        </li>
        <li>
          <Link href="/confidentialite#droit-de-reponse" className={link}>
            {fr.reply.privacy}
          </Link>
        </li>
      </ul>
      <ReplyForm />
    </main>
  );
}
