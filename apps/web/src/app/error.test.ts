import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import ErrorPage from "./error";
import GlobalError from "./global-error";

type Props = { children?: unknown; onClick?: () => void; retry?: () => void };

/** Renders function components by calling them, down to the first element with `onClick`. */
function findOnClick(node: unknown): (() => void) | undefined {
  if (!node || typeof node !== "object") return undefined;
  if (Array.isArray(node)) return node.map(findOnClick).find(Boolean);
  const element = node as ReactElement<Props>;
  if (typeof element.type === "function") {
    return findOnClick((element.type as (props: Props) => unknown)(element.props));
  }
  return element.props.onClick ?? findOnClick(element.props.children);
}

describe.each([
  ["error", ErrorPage],
  ["global-error", GlobalError],
])("%s", (_, Boundary) => {
  it("'Try again' fetches the page again (retry), not only re-renders it (reset)", () => {
    const retry = vi.fn();
    const reset = vi.fn();
    const props = { error: new Error("down"), retry, reset } as Parameters<typeof Boundary>[0];
    findOnClick(Boundary(props))?.();
    expect(retry).toHaveBeenCalledOnce();
    expect(reset).not.toHaveBeenCalled();
  });
});
