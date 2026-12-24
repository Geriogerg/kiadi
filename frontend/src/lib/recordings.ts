// The moment of words in a recording (roadmap S22, CLAUDE.md principle 1: a timestamp for audio
// and video). A link opens the recording at the second the words start where its host says how:
// YouTube's `t` parameter, Vimeo's `#t=…s`, the media fragment `#t=` (W3C Media Fragments) of a
// sound or video file. Elsewhere (Dailymotion, the Assemblée's videos…) the link is left as it
// is and the moment is written next to it.

const YOUTUBE = /(?:^|\.)youtube\.com$/;
const VIMEO = new Set(["vimeo.com", "www.vimeo.com"]);
const VIMEO_VIDEO = /^\/\d+\/?$/;
const MEDIA_FILE = /\.(?:mp3|m4a|aac|oga|ogg|opus|wav|flac|mp4|m4v|webm|mov)$/i;

/** The address of a recording opened at `startMs` (rounded down to the second), or null when
 * its host gives no way to do so. */
export function listenAt(address: string, startMs: number): string | null {
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  const second = String(Math.floor(startMs / 1000));
  const host = url.hostname.toLowerCase();
  const youtube =
    (YOUTUBE.test(host) && url.pathname === "/watch" && url.searchParams.has("v")) ||
    (host === "youtu.be" && url.pathname.length > 1);
  if (youtube) {
    url.searchParams.delete("t");
    url.searchParams.set("t", second);
    return url.toString();
  }
  if (VIMEO.has(host) && VIMEO_VIDEO.test(url.pathname)) {
    url.hash = `t=${second}s`;
    return url.toString();
  }
  if (MEDIA_FILE.test(url.pathname)) {
    url.hash = `t=${second}`;
    return url.toString();
  }
  return null;
}
