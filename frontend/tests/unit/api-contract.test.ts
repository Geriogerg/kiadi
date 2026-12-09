import { describe, expectTypeOf, it } from "vitest";
import type { components } from "@/lib/api/schema";

// The client generated from docs/schemas/openapi.json (make gen-api). These checks run in the
// compiler (pnpm typecheck): a stream event or an error the client cannot type fails the build.
type Schemas = components["schemas"];
type StreamEvent = Schemas["ClaimStreamEvent"];
type DataOf<Name extends StreamEvent["event"]> = Extract<StreamEvent, { event: Name }>["data"];

describe("the generated API client", () => {
  it("types every event of the claim stream by its name", () => {
    expectTypeOf<StreamEvent["event"]>().toEqualTypeOf<
      "passage_classified" | "progress" | "conclusion" | "summary" | "done" | "error"
    >();
    expectTypeOf<DataOf<"passage_classified">>().toEqualTypeOf<Schemas["ClaimPassageOut"]>();
    expectTypeOf<DataOf<"progress">>().toEqualTypeOf<Schemas["ProgressOut"]>();
    expectTypeOf<DataOf<"conclusion">>().toEqualTypeOf<Schemas["ConclusionOut"] | null>();
    expectTypeOf<DataOf<"summary">>().toEqualTypeOf<Schemas["SummaryOut"]>();
    expectTypeOf<DataOf<"done">>().toEqualTypeOf<Schemas["DoneOut"]>();
    expectTypeOf<DataOf<"error">>().toEqualTypeOf<Schemas["ErrorOut"]>();
    expectTypeOf<Schemas["ClaimPassageOut"]>().not.toBeAny();
    expectTypeOf<Schemas["ErrorOut"]["code"]>().toEqualTypeOf<"classifier_refused" | "internal">();
  });

  it("types the feedback on a stance label", () => {
    type Feedback = Schemas["StanceFeedbackIn"];
    expectTypeOf<Feedback["suggested_label"]>().toEqualTypeOf<Schemas["StanceLabel"]>();
    expectTypeOf<Feedback["query_id"]>().toEqualTypeOf<string>();
    expectTypeOf<Feedback["passage_id"]>().toEqualTypeOf<string>();
    expectTypeOf<Feedback["comment"]>().toEqualTypeOf<string | null | undefined>();
  });

  it("types every error as a problem, with when to retry", () => {
    expectTypeOf<Schemas["Problem"]["status"]>().toEqualTypeOf<number>();
    expectTypeOf<NonNullable<Schemas["Problem"]["retry_after_s"]>>().toEqualTypeOf<number>();
  });
});
