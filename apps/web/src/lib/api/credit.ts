/**
 * The API's `Link` header credits the data and links its licences (CC BY 4.0: Open-Meteo and
 * GeoNames; CC BY-SA 4.0: the UK Met Office models used for the UK and Ireland). A file this app serves on the API's behalf (the CSV, a chart) keeps it, so the credit
 * travels with the download.
 */
export function withCredit(upstream: Response, headers: Record<string, string>): Headers {
  const out = new Headers(headers);
  const link = upstream.headers.get("Link");
  if (link) out.set("Link", link);
  return out;
}
