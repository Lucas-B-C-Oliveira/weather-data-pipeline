import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Attribution } from "./attribution";

describe("Attribution", () => {
  const html = renderToStaticMarkup(createElement(Attribution));

  it("credits Open-Meteo and links its licence, as CC BY 4.0 requires", () => {
    expect(html).toContain('href="https://open-meteo.com/"');
    expect(html).toContain('href="https://creativecommons.org/licenses/by/4.0/"');
  });

  it("says what this app changed, and credits GeoNames for the locations", () => {
    expect(html).toMatch(/converted to °F and mph and ranked/);
    expect(html).toContain('href="https://www.geonames.org/"');
  });

  it("credits the UK Met Office's share-alike licence for the UK and Ireland", () => {
    expect(html).toContain('href="https://creativecommons.org/licenses/by-sa/4.0/"');
  });
});
