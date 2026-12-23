const LINK = "underline underline-offset-4 hover:text-foreground";

/**
 * The credit Open-Meteo's licence asks for wherever its data are shown (open-meteo.com/en/licence):
 * a link to Open-Meteo, a link to the licence (CC BY 4.0), what was changed, and GeoNames, the
 * location database behind its geocoding; and the UK Met Office's CC BY-SA 4.0, for the models
 * Open-Meteo uses in the UK and Ireland (open-meteo.com/en/docs/ukmo-api).
 */
export function Attribution() {
  return (
    <p>
      Weather data by{" "}
      <a href="https://open-meteo.com/" className={LINK}>
        Open-Meteo.com
      </a>
      , under{" "}
      <a href="https://creativecommons.org/licenses/by/4.0/" className={LINK}>
        CC BY 4.0
      </a>
      : weather-model values on a 15-minute step, converted to °F and mph and ranked by this
      project. Locations from{" "}
      <a href="https://www.geonames.org/" className={LINK}>
        GeoNames
      </a>{" "}
      (CC BY 4.0), through Open-Meteo's geocoding. For the UK and Ireland the values come from UK
      Met Office models, under{" "}
      <a href="https://creativecommons.org/licenses/by-sa/4.0/" className={LINK}>
        CC BY-SA 4.0
      </a>
      .
    </p>
  );
}
