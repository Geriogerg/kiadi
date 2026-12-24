import { describe, expect, it } from "vitest";
import { listenAt } from "@/lib/recordings";

// S22: a recording opens at the moment of the words, where its host says how (YouTube's `t`,
// Vimeo's `#t=…s`, the media fragment `#t=` of a sound or video file); elsewhere the link stays
// as it is and the moment is written next to it. Invented addresses only.
describe("listenAt", () => {
  it("opens a YouTube video at the second the words start, rounded down", () => {
    expect(listenAt("https://www.youtube.com/watch?v=VideoFictiv1", 65_900)).toBe(
      "https://www.youtube.com/watch?v=VideoFictiv1&t=65",
    );
    expect(listenAt("https://m.youtube.com/watch?v=VideoFictiv1", 65_000)).toBe(
      "https://m.youtube.com/watch?v=VideoFictiv1&t=65",
    );
    expect(listenAt("https://youtu.be/VideoFictiv1", 65_000)).toBe(
      "https://youtu.be/VideoFictiv1?t=65",
    );
  });

  it("replaces a moment the address already gives", () => {
    expect(listenAt("https://www.youtube.com/watch?t=12&v=VideoFictiv1", 65_000)).toBe(
      "https://www.youtube.com/watch?v=VideoFictiv1&t=65",
    );
    expect(listenAt("https://vimeo.com/100000001#t=10s", 65_000)).toBe(
      "https://vimeo.com/100000001#t=65s",
    );
  });

  it("opens a Vimeo video at its second", () => {
    expect(listenAt("https://vimeo.com/100000001", 65_000)).toBe(
      "https://vimeo.com/100000001#t=65s",
    );
  });

  it("opens a sound or a video file at its second", () => {
    expect(listenAt("https://radio-fictive.example/podcasts/episode-12.mp3", 65_000)).toBe(
      "https://radio-fictive.example/podcasts/episode-12.mp3#t=65",
    );
    expect(listenAt("https://radio-fictive.example/archives/Emission.MP4?v=2", 0)).toBe(
      "https://radio-fictive.example/archives/Emission.MP4?v=2#t=0",
    );
  });

  it("gives nothing for a page whose host says no way to open it at a moment", () => {
    for (const url of [
      "https://www.dailymotion.com/video/x0fictif",
      "https://videos.assemblee-nationale.fr/video.99999999_fictive",
      "https://www.journal-fictif.example/politique/article-42",
      "https://www.youtube.com/@chaine-fictive",
      "https://vimeo.com/channels/chaine-fictive",
      "ftp://radio-fictive.example/episode-12.mp3",
      "javascript:alert(1)",
      "pas une adresse",
    ]) {
      expect(listenAt(url, 65_000), url).toBeNull();
    }
  });
});
