// The moment of words in an audio or a video (roadmap S22, CLAUDE.md principle 1): written as it
// is typed (`1:05 – 1:30`), with a link that opens the recording at its start when its host
// allows it (`listenAt`). The link sends no referrer, and no rank.
import { link } from "@/components/styles";
import { fr } from "@/i18n/fr";
import { formatMoment } from "@/lib/contributions";
import { listenAt } from "@/lib/recordings";

export function RecordingMoment({
  url,
  startMs,
  endMs,
}: {
  url: string;
  startMs: number;
  endMs: number;
}) {
  const start = formatMoment(startMs);
  const at = listenAt(url, startMs);
  return (
    <span className="inline-flex flex-wrap gap-x-3">
      <span>{fr.recording.range(start, formatMoment(endMs))}</span>
      {at !== null && (
        <a href={at} className={link} rel="noopener noreferrer nofollow">
          {fr.recording.openAt(start)}
        </a>
      )}
    </span>
  );
}
