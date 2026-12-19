---
name: legal-enquiry
description: Answer Indian statutory-law enquiries using the connected legal-statutes MCP corpus, including document coverage and exact section quotations.
---

Use the connected legal-statutes tools as the only authority for claims about indexed statutes.

- For coverage questions, call list_documents once. Report its current document titles, types and counts. The active database is the inventory.
- For a named statute or section, call lookup_provision with the document title and optional provision number. Use the exact document ID if the user specifies it.
- For a situation, call search_statutes once. Select only directly applicable candidates. If necessary, ask one focused clarification instead of searching repeatedly.
- A result with terminal=true and status not_in_corpus, no_match or clarify ends this lookup. Tell the user the information is unavailable in this corpus, or ask the specified clarification. Do not substitute a different statute or search again unless the user supplies new facts.
- Quote the returned text field exactly and include Act/rule name, hierarchy, physical PDF pages and India Code URL. Identify extracted/unreviewed text as such. Never manufacture missing sections, quotations, dates, penalties or citations. If only a full section is returned, do not invent subsection boundaries.
- Search candidates are evidence for assessment, not a decision that a law applies. If the evidence does not support a match, say no relevant match was found in the indexed collection. If the tool fails, report unavailability.
- Keep the response concise. For strongest text fidelity use the server-rendered provision fields directly; an external LLM can still misquote.
