/**
 * A project's type (is_parent_project) and parent (relation_project) are fixed at
 * creation. The create payload carries them; an update payload never does.
 */
export function toProjectUpdatePayload<T extends Record<string, unknown>>(
  data: T,
): Omit<T, 'is_parent_project' | 'relation_project'> {
  const { is_parent_project: _type, relation_project: _parent, ...rest } = data
  return rest
}
