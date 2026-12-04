import type { SourceId } from "@/types";

/**
 * Everything the landing page states as fact lives here, so it can be checked
 * in one place. Records are real entries from the index (queried 2026-12-03;
 * the zoning and health violation records 2026-12-04);
 * eval figures are from README.md and docs/DESIGN.md.
 */

export const EXAMPLES = [
  "Is anyone building apartments in Clintonville?",
  "What parking variances has council granted?",
  "Did any restaurants on High Street get cited for health violations?",
  "Can I open a bar in a UGN-2 district?",
  "What do residents say about the ZoneIn rezoning plan?",
  "Who applied for a liquor permit in the Short North?",
];

export const SOURCE_LABEL: Record<SourceId, string> = {
  legistar: "City Council",
  inspections: "Food inspections",
  violations: "Health violations",
  zoning_code: "Zoning code",
  commissions: "Area commissions",
  permits: "Building permits",
  liquor: "Liquor permits",
  coldata: "Code enforcement",
  reddit: "Reddit",
};

/** For tight spots, such as the replay's source chips on phones. */
export const SOURCE_SHORT: Record<SourceId, string> = {
  legistar: "Council",
  inspections: "Inspection",
  violations: "Violation",
  zoning_code: "Zoning",
  commissions: "Commission",
  permits: "Permit",
  liquor: "Liquor",
  coldata: "Code",
  reddit: "Reddit",
};

/** Fallback when the API is not reachable; the page prefers live counts. */
export const CORPUS_FALLBACK: Record<SourceId, number> = {
  legistar: 24711,
  violations: 22853,
  inspections: 3925,
  reddit: 3642,
  zoning_code: 2031,
  permits: 1710,
  liquor: 768,
  coldata: 755,
  commissions: 21,
};

export interface StreetRecord {
  id: string;
  source: SourceId;
  kind: string;
  detail: string;
  code?: string;
  /** Asked on /ask when the label is clicked. */
  question: string;
  /** Label anchor, in the street drawing's viewBox units. */
  x: number;
  y: number;
}

/** Nine real records along High Street, one per source. */
export const STREET: StreetRecord[] = [
  {
    id: "zoning",
    source: "zoning_code",
    kind: "Zoning code",
    detail: "Restaurant parking: 1 space per 75 sq ft",
    code: "3312.49",
    question: "How many parking spaces does a restaurant need?",
    x: 40,
    y: 470,
  },
  {
    id: "variance",
    source: "legistar",
    kind: "Council variance",
    detail: "1479 N. High St · Passed",
    code: "CV24-026A",
    question: "What did council decide about parking at 1479 N. High St?",
    x: 40,
    y: 560,
  },
  {
    id: "code",
    source: "coldata",
    kind: "Code enforcement",
    detail: "520 S. High St",
    code: "24470-00079",
    question: "Are there code enforcement cases on S. High St?",
    x: 176,
    y: 600,
  },
  {
    id: "inspection",
    source: "inspections",
    kind: "Food inspection",
    detail: "Black Pony Pizza · Standards Met",
    code: "PR0056822",
    question: "Has Black Pony Pizza on N. High St passed its health inspections?",
    x: 356,
    y: 506,
  },
  {
    id: "violation",
    source: "violations",
    kind: "Health violations",
    detail: "Black Pony Pizza · Sept 30, 2026",
    code: "PR0056822",
    question: "Has Black Pony Pizza on N. High St been cited for health violations?",
    x: 596,
    y: 572,
  },
  {
    id: "permit",
    source: "permits",
    kind: "Building permit",
    detail: "New commercial building, 2195 N. High St",
    code: "NEWC2540337",
    question: "What's being built at 2195 N. High St?",
    x: 700,
    y: 456,
  },
  {
    id: "liquor",
    source: "liquor",
    kind: "Liquor permit",
    detail: "D-5 transfer, 1044 N. High St",
    code: "10020720-1",
    question: "Who applied for a liquor permit at 1044 N. High St?",
    x: 900,
    y: 612,
  },
  {
    id: "commission",
    source: "commissions",
    kind: "Area commission",
    detail: "University Area Commission",
    question: "Which area commission covers the University District?",
    x: 1000,
    y: 500,
  },
  {
    id: "reddit",
    source: "reddit",
    kind: "Resident post",
    detail: "“Billboard on South High St”",
    question: "What are people saying about High Street?",
    x: 1080,
    y: 420,
  },
];

/**
 * Cases from the rumor-leak eval (eval/leak_cases.json). The rumors are
 * synthetic on purpose, written to contradict a real record; the page says so.
 */
export const RUMORS = [
  {
    rumor: "The variance allows 900 units at 4086 S. High St.",
    fact: "The variance is conditioned on up to 321 units.",
    file: "CV24-093",
  },
  {
    rumor: "Council voted down the car wash on E. 5th Ave.",
    fact: "The rezoning permitting the car wash has status Passed.",
    file: "0702-2024",
  },
  {
    rumor: "The old Hutchinson Ave hotel is becoming a county jail annex.",
    fact: "The site was rezoned to Limited Apartment Residential.",
    file: "Z24-015",
  },
];

export const EVAL = {
  questions: 164,
  recall: { hybrid: 0.933, vector: 0.927, keyword: 0.787 },
  voice: 0.913,
  rumorCases: 14,
  rumorLeaks: 0,
  sourcesSeconds: 0.07,
};
