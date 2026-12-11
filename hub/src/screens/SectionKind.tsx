/** A2: the user overrides the service rule for one section (PATCH /api/sections/{id}).
 *  null = the title rule decides (Index, Contents, Chapter Review… are service). */
export type SectionKind = "content" | "service" | null;

export function SectionKindControl({ kind, service, onChange }: {
  kind: SectionKind; service: boolean; onChange?: (kind: SectionKind) => void;
}) {
  const auto = kind == null ? `Automatic by title: ${service ? "service" : "content"}` : "Automatic by title";
  return (
    <div className="row caption">
      <label>Section kind{" "}
        <select aria-label="Section kind" value={kind ?? "auto"} disabled={!onChange}
          onChange={(e) => onChange?.(e.target.value === "auto" ? null : (e.target.value as SectionKind))}>
          <option value="auto">{auto}</option>
          <option value="content">Content: searched and matched</option>
          <option value="service">Service: reader only</option>
        </select>
      </label>
      {service && <span className="dim">Service section: shown in the reader, never matched.</span>}
    </div>
  );
}
