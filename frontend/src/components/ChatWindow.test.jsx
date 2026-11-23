import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import ChatWindow from "./ChatWindow";
import { AuthProvider } from "../hooks/useAuth";
import { fetchHistory } from "../api/apiClient";

// jsdom does not implement scrollIntoView; ChatWindow calls it on every
// message update, so stub it out for this test environment.
window.HTMLElement.prototype.scrollIntoView = jest.fn();

jest.mock("../api/apiClient", () => ({
  postChat: jest.fn(),
  fetchHistory: jest.fn(),
}));

test("mounts without throwing and renders both bubbles from a single history document", async () => {
  // react-scripts' default jest config resets mock implementations before
  // each test, so the resolved value must be set inside the test body.
  fetchHistory.mockResolvedValue({
    data: [
      {
        user_input: "hi",
        model_response: "1. Try this: breathe",
        crisis_flag: true,
      },
    ],
  });

  const { container } = render(
    <AuthProvider>
      <ChatWindow userId="test-user" />
    </AuthProvider>
  );

  await waitFor(() => {
    expect(screen.getByText("hi")).toBeInTheDocument();
  });

  const bubbles = container.querySelectorAll(".bubble-text");
  expect(bubbles).toHaveLength(2);
  expect(bubbles[0].textContent).toBe("hi");
  expect(bubbles[1].textContent).toContain("breathe");
});
