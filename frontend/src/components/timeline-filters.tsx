import Link from "next/link";
import { useId } from "react";
import { fr } from "@/i18n/fr";
import { isFiltered, profileHref, type ProfileFilters } from "@/lib/profile";
import { control, link, quietButton } from "@/components/styles";

/**
 * The period of the timeline: a plain form that the browser sends itself (GET), so it works
 * without JavaScript. The chosen theme is kept; the timeline starts again from its first page.
 */
export function TimelineFilters({
  personId,
  filters,
}: {
  personId: string;
  filters: ProfileFilters;
}) {
  const id = useId();
  return (
    <form method="get" action={profileHref(personId)}>
      <fieldset className="flex flex-wrap items-end gap-3">
        <legend className="mb-2 font-medium">{fr.profile.filters.title}</legend>
        {filters.theme !== null && <input type="hidden" name="theme" value={filters.theme} />}
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-from`} className="text-sm">
            {fr.profile.filters.from}
          </label>
          <input
            id={`${id}-from`}
            type="date"
            name="du"
            defaultValue={filters.from ?? ""}
            className={control}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-to`} className="text-sm">
            {fr.profile.filters.to}
          </label>
          <input
            id={`${id}-to`}
            type="date"
            name="au"
            defaultValue={filters.to ?? ""}
            className={control}
          />
        </div>
        <button type="submit" className={quietButton}>
          {fr.profile.filters.submit}
        </button>
        {isFiltered(filters) && (
          <Link href={profileHref(personId)} className={link}>
            {fr.profile.filters.reset}
          </Link>
        )}
      </fieldset>
    </form>
  );
}
