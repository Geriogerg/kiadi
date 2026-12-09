import type { Metadata } from "next";
import { SearchForm } from "@/components/search-form";
import { fr } from "@/i18n/fr";

export const metadata: Metadata = {
  title: fr.search.title,
};

export default function SearchPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{fr.search.title}</h1>
      <p>{fr.search.intro}</p>
      <SearchForm />
    </main>
  );
}
