import { toDatasetPayload } from "./datasetFormatter";

test("toDatasetPayload returns null user_id for an undefined userId without throwing", () => {
  const payload = toDatasetPayload({ userId: undefined, text: "hi" });
  expect(payload.user_id).toBeNull();
  expect(payload.user_input).toBe("hi");
});

test("toDatasetPayload preserves a 0 risky_term_count instead of overwriting it with a default", () => {
  const payload = toDatasetPayload({
    userId: "u1",
    text: "hi",
    extra: { risky_term_count: 0 },
  });
  expect(payload.risky_term_count).toBe(0);
});
