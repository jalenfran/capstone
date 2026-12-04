import type { Citation } from "@/types";

/**
 * A real answer, captured from the running system on 2026-12-03 with the
 * default settings (6 sources, 35% community weight, qwen3.5:9b). The landing
 * page replays it as a demonstration and labels it as an example; it is not
 * edited, so what the page shows is what the product produced.
 */
export const EXAMPLE_QUESTION = "Is anyone building apartments in Clintonville?";

export const EXAMPLE_ANSWER = "**Official Record**\nYes, recent City Council variances show that new apartment units are being built or converted in Clintonville:\n*   A variance was passed to convert an existing office space at **26 W. Henderson Rd.** into a second dwelling unit, creating a two-unit dwelling [1].\n*   A variance was passed to build two single-unit dwellings (carriage houses) on a reduced lot area at **23 Arden Rd.** [5].\n\n**Community Voices**\nResidents express mixed opinions about current development activity:\n*   One resident notes they have seen \"little to no development on high street in Clintonville\" despite zoning updates, pointing out several empty lots on the south side [6].\n*   Another commenter suggests that if the commission focused on design rather than blocking multi-story buildings, there would be more construction maintaining the neighborhood's vibe [6].";

export const EXAMPLE_CITATIONS: Omit<Citation, "snippet" | "score">[] = [
  {
    "number": 1,
    "tier": "official",
    "source": "legistar",
    "title": "Council Variance #CV25-036, 26 W. HENDERSON RD. (43214)",
    "url": "https://columbus.legistar.com/Gateway.aspx?M=L&ID=134093",
    "date": "2025-06-12",
    "status": "Passed",
    "file_number": "1708-2025"
  },
  {
    "number": 2,
    "tier": "official",
    "source": "legistar",
    "title": "Council Variance #CV24-099, 625 E. NORTH BROADWAY (43214)",
    "url": "https://columbus.legistar.com/Gateway.aspx?M=L&ID=131517",
    "date": "2024-10-03",
    "status": "Passed",
    "file_number": "2762-2024"
  },
  {
    "number": 3,
    "tier": "official",
    "source": "legistar",
    "title": "Council Variance #CV23-139, 476-482 E. WEBER RD. (43202)",
    "url": "https://columbus.legistar.com/Gateway.aspx?M=L&ID=130916",
    "date": "2024-07-12",
    "status": "Passed",
    "file_number": "2165-2024"
  },
  {
    "number": 4,
    "tier": "official",
    "source": "legistar",
    "title": "Council Variance #CV23-140, 204-210 W. WEBER RD. (43202)",
    "url": "https://columbus.legistar.com/Gateway.aspx?M=L&ID=130827",
    "date": "2024-07-05",
    "status": "Passed",
    "file_number": "2076-2024"
  },
  {
    "number": 5,
    "tier": "official",
    "source": "legistar",
    "title": "Council Variance #CV24-101, 23 ARDEN RD. (43214)",
    "url": "https://columbus.legistar.com/Gateway.aspx?M=L&ID=132359",
    "date": "2024-12-20",
    "status": "Passed",
    "file_number": "0005-2025"
  },
  {
    "number": 6,
    "tier": "community",
    "source": "reddit",
    "title": "Clintonville Development",
    "url": "https://www.reddit.com/r/Columbus/comments/1spzkjc/clintonville_development/",
    "date": "2026-04-19",
    "status": "",
    "file_number": ""
  }
];
