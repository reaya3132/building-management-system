import { describe, expect, it } from 'vitest'
import { toProjectUpdatePayload } from '../projectPayload'

describe('toProjectUpdatePayload', () => {
  it('drops is_parent_project and relation_project from an edit', () => {
    const payload = toProjectUpdatePayload({ name: 'פרויקט', city: 'חיפה', is_parent_project: false, relation_project: 7 })
    expect(payload).toEqual({ name: 'פרויקט', city: 'חיפה' })
    expect('is_parent_project' in payload).toBe(false)
    expect('relation_project' in payload).toBe(false)
  })

  it('does not mutate the original (create) payload', () => {
    const create = { name: 'תת', is_parent_project: false, relation_project: 3 }
    toProjectUpdatePayload(create)
    expect(create).toEqual({ name: 'תת', is_parent_project: false, relation_project: 3 })
  })
})
