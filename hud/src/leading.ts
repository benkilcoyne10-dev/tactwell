/** Leading indicators on each mission card (BACKLOG §23), from GET /api/leading: the inputs that predict the
 * outcome, last 7 days against the 7 before. The server words each row (basil/cos/leading.py card_rows: the
 * singular, "N the week before", which rows get a "+1"), so this file is types only and costs the build nothing. */
export type Row = { name: string; n: string; label: string; was: string; tap: boolean };
export type LeadGroup = { mission: string; name: string; rows: Row[] };
export type Leading = { since: string; missions: LeadGroup[]; line: string };
