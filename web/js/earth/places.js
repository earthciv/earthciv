// The words for a place of another edition on Earth: in its tooltip, its card and the search box.
//
// A region with a `kind` of its own (docs/DATA_CONTRACTS.md, world.json `states`) is not one of the country's: the
// Israeli localities in the West Bank, say, which Israel's statistics bureau counts. It is called by that kind, and
// neither it nor its cities are said to be in the country, only in the country's edition.

/** What kind of place a region is: "State", "Region". */
export const regionKind = (ed, region) => region?.kind || ed.terms?.region?.one || "Region";

/** What a region is: "State of the U.S.", or "Region in the Israel edition". */
export const regionLine = (ed, region) =>
  region?.kind ? `${region.kind} in the ${ed.name} edition` : `${regionKind(ed, region)} of ${ed.the || ed.name}`;

/** Where a city is: "California, United States", or the region alone. */
export const cityLine = (ed, region) => [region?.name, region?.kind ? null : ed.name].filter(Boolean).join(", ");

/** Whose place it is, after its kind: "City · Canada", or "City · Israel edition". */
export const whose = (ed, region) => (region?.kind ? `${ed.name} edition` : ed.name);
