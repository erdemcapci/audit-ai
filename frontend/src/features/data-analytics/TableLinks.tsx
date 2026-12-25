import { useState } from "react";
import { Badge } from "../../components/Badge";
import { linkText, unlinkedTables } from "./model";
import type { Assessment, ColumnRef, TableLink } from "./types";

type Pair = { left: ColumnRef; right: ColumnRef };
const EMPTY: Pair = { left: { table: "", column: "" }, right: { table: "", column: "" } };

/** How the selected tables can be joined. Found in the values; the auditor can add a link the values do not show. */
export function TableLinks({ assessment, canWrite, busy, onSave }: {
  assessment: Assessment;
  canWrite: boolean;
  busy: boolean;
  onSave: (links: Pair[]) => Promise<boolean>;
}) {
  const [pair, setPair] = useState<Pair>(EMPTY);
  if (assessment.tables.length < 2) return null;
  const links = assessment.table_links;
  const own = links.filter((l) => l.source === "auditor");
  const alone = unlinkedTables(assessment);
  const pending = assessment.pending.length > 0;
  const ready = Boolean(pair.left.column && pair.right.column && pair.left.table !== pair.right.table);
  const pairs = (list: TableLink[]) => list.map(({ left, right }) => ({ left, right }));

  const side = (key: "left" | "right", label: string) => (
    <>
      <select aria-label={`${label} table`} value={pair[key].table} onChange={(e) => setPair({ ...pair, [key]: { table: e.target.value, column: "" } })}>
        <option value="">Table…</option>
        {assessment.tables.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
      </select>
      <select aria-label={`${label} column`} value={pair[key].column} disabled={!pair[key].table} onChange={(e) => setPair({ ...pair, [key]: { ...pair[key], column: e.target.value } })}>
        <option value="">Column…</option>
        {assessment.tables.find((t) => t.id === pair[key].table)?.columns.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
      </select>
    </>
  );

  return (
    <section className="da-links">
      <h5>How the tables fit together</h5>
      <p className="muted da-hint">Found automatically by comparing the values. Add a link only if you know two columns match and it is not listed.{alone.length ? ` Not linked to any other table: ${alone.join(", ")}.` : ""}</p>
      {links.length ? (
        <ul className="da-list">
          {links.map((l, i) => (
            <li key={i}>
              {linkText(assessment, l)}{" "}
              {l.source === "auditor" ? <Badge tone="blue">Added by auditor</Badge> : null}{" "}
              {l.source === "auditor" && canWrite ? <button className="da-link" disabled={busy || pending} onClick={() => void onSave(pairs(own.filter((o) => o !== l)))}>Remove</button> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {canWrite ? (
        <div className="da-actions">
          {side("left", "First")} <span>=</span> {side("right", "Second")}
          <button className="da-btn" disabled={!ready || busy || pending} onClick={() => void onSave([...pairs(own), pair]).then((ok) => ok && setPair(EMPTY))}>Add link</button>
          {pending ? <span className="muted da-hint">Decide on the proposed changes first.</span> : null}
        </div>
      ) : null}
    </section>
  );
}
