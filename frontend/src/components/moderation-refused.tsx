// Why a moderation page shows nothing: signed out, not a moderator, gone, or a failure.
import Link from "next/link";
import { fr } from "@/i18n/fr";
import type { ModerationFailure } from "@/lib/moderation";
import { link } from "@/components/styles";

export function ModerationRefused({ failure }: { failure: ModerationFailure }) {
  if (failure.kind === "signed-out") {
    return (
      <div className="flex flex-col gap-4">
        <p>{fr.moderation.signedOut}</p>
        <p>
          <Link href="/connexion" className={link}>
            {fr.account.nav.signIn}
          </Link>
        </p>
      </div>
    );
  }
  if (failure.kind === "forbidden") return <p role="alert">{fr.moderation.forbidden}</p>;
  if (failure.kind === "missing") return <p role="alert">{fr.moderation.item.notFound}</p>;
  return <p role="alert">{failure.message}</p>;
}
