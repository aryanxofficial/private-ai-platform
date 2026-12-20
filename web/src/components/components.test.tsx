import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Tool } from "../api";
import { HISTORY_TURNS, historyPayload } from "./Chat";
import { DataTable } from "./DataTable";
import { buildArgs } from "./ToolRunner";

afterEach(cleanup);

const tool: Tool = {
  name: "inventory.search_vehicles",
  description: "Find vehicles",
  parameters: {
    properties: {
      body_type: { type: "string", enum: ["SUV", "Sedan"] },
      max_price_inr: { type: "integer", minimum: 0 },
      city: { type: "string", maxLength: 60 },
    },
  },
};

describe("buildArgs", () => {
  it("drops empty fields and coerces numbers", () => {
    expect(buildArgs(tool, { body_type: "SUV", max_price_inr: "1500000", city: "" })).toEqual({
      body_type: "SUV",
      max_price_inr: 1500000,
    });
  });
});

describe("DataTable", () => {
  it("renders rows from data, formats numbers, and escapes text", () => {
    render(<DataTable columns={["model_name", "price"]} rows={[["<img src=x onerror=alert(1)>", 1450000]]} truncated />);
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText((1450000).toLocaleString("en-IN"))).toBeTruthy();
    expect(screen.getByText(/first 1 rows/)).toBeTruthy();
  });
});

describe("historyPayload", () => {
  it("sends only the last turns, as text", () => {
    const turns = Array.from({ length: 10 }, (_, i) => ({
      role: (i % 2 ? "assistant" : "user") as "user" | "assistant",
      text: `t${i}`,
      tables: [],
      notices: [],
    }));
    const payload = historyPayload(turns);
    expect(payload).toHaveLength(HISTORY_TURNS);
    expect(payload[0]).toEqual({ role: "user", text: "t4" });
  });
});
