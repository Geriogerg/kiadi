import Link from "next/link";
import { fr } from "@/i18n/fr";
import { link } from "@/components/styles";

/** Shown on every page: how to read what the site shows, and where the method is explained. */
export function MethodBanner() {
  return (
    <aside
      role="note"
      aria-label={fr.banner.label}
      className="border-b border-border bg-surface py-2 text-sm"
    >
      <p className="mx-auto max-w-5xl px-4 sm:px-6">
        {fr.banner.text}{" "}
        <Link href="/methodologie" className={link}>
          {fr.banner.link}
        </Link>
      </p>
    </aside>
  );
}
