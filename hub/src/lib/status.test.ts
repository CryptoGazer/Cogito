import { describe, expect, it } from "vitest";

import { apiMessage, capLook, errorText, serverNote, type RoleStatus } from "./status";

const down: RoleStatus = { role: "setup", configured: true, ok: false, model: "qwen3.8-27b-ud-iq3_xxs",
  detail: "not answering at http://127.0.0.1:13308/v1; start it: bash scripts/run-qwen-setup-mac.sh", start: "bash scripts/run-qwen-setup-mac.sh" };

describe("honest hub", () => {
  it("shows the API's own sentence, not the raw HTTP error", () => {
    expect(apiMessage(503, JSON.stringify({ detail: "Search needs the embedding server, and it does not answer." })))
      .toBe("Search needs the embedding server, and it does not answer.");
    expect(apiMessage(500, "Internal Server Error")).toBe("500: Internal Server Error");
    expect(apiMessage(502, "")).toBe("The server answered 502.");
  });

  it("says why a button is off and how to start the server", () => {
    expect(serverNote(down, "Markup model")).toBe(
      "Markup model (qwen3.8-27b-ud-iq3_xxs) is not running: not answering at http://127.0.0.1:13308/v1; start it: bash scripts/run-qwen-setup-mac.sh.");
    expect(serverNote({ ...down, ok: true }, "Markup model")).toBeNull();
    expect(serverNote({ ...down, configured: false }, "Markup model")).toBeNull();   // a stub badge instead
    expect(serverNote(undefined, "Markup model")).toBeNull();
  });

  it("an error reads as a sentence", () => {
    expect(errorText(new Error("Search needs the embedding server."))).toBe("Search needs the embedding server.");
    expect(errorText("plain")).toBe("plain");
  });

  it("offline is its own look in the footer", () => {
    expect(capLook("offline")).toBe("offline");
    expect(capLook("stub")).toBe("stub");
    expect(capLook("fake")).toBe("stub");
    expect(capLook("real")).toBe("");
  });
});
