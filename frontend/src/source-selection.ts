/** A citation must identify its source; opening the primary source is a separate action. */
export type SourceSelection =
  | { kind: 'primary' }
  | { kind: 'source'; sourceId: unknown }
  | { kind: 'evidence'; evidence: { source_id?: unknown; quote: string } }

export function resolveSourceId(
  item: { source: string; sourceIds?: readonly string[] },
  selection: SourceSelection,
): string | null {
  const id = selection.kind === 'primary' ? item.source
    : selection.kind === 'source' ? selection.sourceId
    : selection.evidence.source_id

  // Preserve exact IDs. Missing, blank and foreign IDs never become the first source.
  return typeof id === 'string' && id.trim().length > 0 && item.sourceIds?.includes(id) ? id : null
}
