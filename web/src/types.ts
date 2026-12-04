export type Tier = "official" | "community";
export type SourceId =
  | "legistar"
  | "coldata"
  | "permits"
  | "liquor"
  | "inspections"
  | "violations"
  | "commissions"
  | "zoning_code"
  | "reddit";

export interface Citation {
  number: number;
  tier: Tier;
  title: string;
  url: string;
  date: string | null;
  status: string;
  file_number: string;
  source: SourceId | string;
  snippet: string;
  score: number;
}

export interface IndexStatus {
  elasticsearch: { url: string; reachable: boolean };
  index: {
    name: string;
    exists: boolean;
    chunks: number;
    tiers: Partial<Record<Tier, number>>;
    sources: Record<string, number>;
  };
  llm: string | null;
  embedder: { name: string; dimensions: number } | null;
  error?: string;
}

/** Discriminated union of everything /api/ask can emit. */
export type AskEvent =
  | {
      type: "citations";
      citations: Citation[];
      warnings: string[];
      official_count: number;
      community_count: number;
      llm: string;
    }
  | { type: "token"; text: string }
  | { type: "done" }
  | { type: "error"; code: string; message: string };

export interface AskOptions {
  question: string;
  k: number;
  tiers: Tier[] | null;
  communityWeight: number;
}
