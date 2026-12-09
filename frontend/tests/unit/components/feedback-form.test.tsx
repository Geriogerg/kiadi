import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FeedbackForm } from "@/components/feedback-form";
import { fr } from "@/i18n/fr";
import { passage, passageId, problem, QUERY_ID } from "../support/fixtures";
import { stubFetch } from "../support/fetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const noContent = () => new Response(null, { status: 204 });

function open(rank = 1): void {
  fireEvent.click(screen.getByRole("button", { name: fr.feedback.openLabel(rank) }));
}

function send(): void {
  fireEvent.click(screen.getByRole("button", { name: fr.feedback.submit }));
}

describe("FeedbackForm", () => {
  it("offers every label but the one shown", () => {
    stubFetch(noContent);
    render(<FeedbackForm queryId={QUERY_ID} passage={passage(1, "supports")} />);

    expect(screen.queryByRole("radiogroup")).toBeNull();
    open();

    expect(screen.getAllByRole("radio").map((radio) => radio.getAttribute("value"))).toEqual([
      "contradicts",
      "nuanced",
      "off_topic",
    ]);
    expect(screen.getByRole("radiogroup", { name: fr.feedback.legend })).toBeDefined();
  });

  it("sends the suggested label and the comment, then confirms", async () => {
    const sent = stubFetch(noContent);
    render(<FeedbackForm queryId={QUERY_ID} passage={passage(1, "supports")} />);

    open();
    fireEvent.click(screen.getByRole("radio", { name: fr.feedback.labels.nuanced }));
    fireEvent.change(screen.getByRole("textbox", { name: fr.feedback.commentLabel }), {
      target: { value: "Le passage pose une condition." },
    });
    send();

    expect((await screen.findByRole("status")).textContent).toBe(fr.feedback.sent);
    expect(sent).toEqual([
      {
        url: "http://api.test/v1/stance-feedback",
        method: "POST",
        body: {
          query_id: QUERY_ID,
          passage_id: passageId(1),
          suggested_label: "nuanced",
          comment: "Le passage pose une condition.",
        },
      },
    ]);
    // Sent once: the form and its button are gone.
    expect(screen.queryByRole("radiogroup")).toBeNull();
    expect(screen.queryByRole("button", { name: fr.feedback.openLabel(1) })).toBeNull();
  });

  it("asks for a label before sending anything", () => {
    const sent = stubFetch(noContent);
    render(<FeedbackForm queryId={QUERY_ID} passage={passage(1, "supports")} />);

    open();
    send();

    expect(screen.getByRole("alert").textContent).toBe(fr.feedback.errors.choose);
    expect(sent).toEqual([]);
  });

  it("bounds the comment to what the API accepts", () => {
    stubFetch(noContent);
    render(<FeedbackForm queryId={QUERY_ID} passage={passage(1, "supports")} />);

    open();

    const comment = screen.getByRole("textbox", { name: fr.feedback.commentLabel });
    expect(comment.getAttribute("maxlength")).toBe("500");
    expect(screen.getByText(fr.feedback.commentHint(500))).toBeDefined();
  });

  it.each([
    [429, fr.feedback.errors.full],
    [409, fr.feedback.errors.gone],
    [404, fr.feedback.errors.gone],
    [422, fr.feedback.errors.invalid],
    [500, fr.feedback.errors.other],
  ])("a refusal %i says what happened and keeps what was typed", async (status, message) => {
    stubFetch(() => problem(status));
    render(<FeedbackForm queryId={QUERY_ID} passage={passage(1, "supports")} />);

    open();
    fireEvent.click(screen.getByRole("radio", { name: fr.feedback.labels.off_topic }));
    send();

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(
      (screen.getByRole("radio", { name: fr.feedback.labels.off_topic }) as HTMLInputElement)
        .checked,
    ).toBe(true);
  });

  it("can be closed without sending", () => {
    const sent = stubFetch(noContent);
    render(<FeedbackForm queryId={QUERY_ID} passage={passage(1, "supports")} />);

    open();
    fireEvent.click(screen.getByRole("button", { name: fr.feedback.cancel }));

    expect(screen.queryByRole("radiogroup")).toBeNull();
    expect(screen.getByRole("button", { name: fr.feedback.openLabel(1) })).toBeDefined();
    expect(sent).toEqual([]);
  });
});
