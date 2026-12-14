import { createRef } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { EntityDocument } from '../../../lib/documentsApi'
import EntityDocuments, { type EntityDocumentsHandle } from '../EntityDocuments'

vi.mock('../../../lib/api', () => ({ default: {} }))
vi.mock('../../DocumentViewerModal', () => ({
  default: ({ isOpen, document: doc }: { isOpen: boolean; document: { file_path: string } | null }) =>
    (isOpen && doc ? <div>viewing {doc.file_path}</div> : null),
}))

const doc = (id: number, name: string, link = 'old'): EntityDocument => ({
  id, file_name: name, preview_url: `/${link}/${id}`, download_url: `/${link}/${id}/d`,
  uploaded_at: '2026-12-14T08:00:00Z', uploaded_by: { id: 5, full_name: 'דנה' },
})
const source = { list: vi.fn(), upload: vi.fn(), remove: vi.fn() }
const file = (name: string) => new File(['x'], name, { type: 'application/pdf' })

beforeEach(() => {
  vi.resetAllMocks()
  source.list.mockResolvedValue([doc(1, 'אישור.pdf')])
})

describe('EntityDocuments', () => {
  it('lists documents with who uploaded them; a viewer can only view and download', async () => {
    render(<EntityDocuments source={source} canChange={false} />)
    expect(await screen.findByRole('button', { name: 'אישור.pdf' })).toBeInTheDocument()
    expect(screen.getByText(/דנה/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'הורדת אישור.pdf' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'מחיקת אישור.pdf' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'העלאת מסמכים' })).toBeNull()
  })

  it('opens a document with a fresh link', async () => {
    const u = userEvent.setup()
    render(<EntityDocuments source={source} canChange />)
    await screen.findByRole('button', { name: 'אישור.pdf' })
    source.list.mockResolvedValue([doc(1, 'אישור.pdf', 'fresh')])
    await u.click(screen.getByRole('button', { name: 'אישור.pdf' }))
    expect(await screen.findByText('viewing /fresh/1')).toBeInTheDocument()
  })

  it('deletes only after a confirmation that names the file', async () => {
    const u = userEvent.setup()
    const onChanged = vi.fn()
    render(<EntityDocuments source={source} canChange onChanged={onChanged} />)
    await u.click(await screen.findByRole('button', { name: 'מחיקת אישור.pdf' }))
    expect(screen.getByText(/"אישור.pdf" יימחק לצמיתות/)).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'ביטול' }))
    expect(source.remove).not.toHaveBeenCalled()
    await u.click(screen.getByRole('button', { name: 'מחיקת אישור.pdf' }))
    source.list.mockResolvedValue([])
    await u.click(screen.getByRole('button', { name: 'מחיקה' }))
    expect(source.remove).toHaveBeenCalledWith(1)
    expect(await screen.findByText(/אין מסמכים/)).toBeInTheDocument()
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  it('uploads several files, also by drag and drop, and reports a refusal', async () => {
    const u = userEvent.setup()
    source.upload.mockResolvedValue([])
    render(<EntityDocuments source={source} canChange />)
    await screen.findByRole('button', { name: 'אישור.pdf' })
    const files = [file('a.pdf'), file('b.pdf')]
    await u.upload(screen.getByLabelText('בחירת קבצים: מסמכים'), files)
    expect(source.upload).toHaveBeenCalledWith(files)
    await waitFor(() => expect(screen.getByRole('button', { name: 'העלאת מסמכים' })).toBeEnabled())
    source.upload.mockRejectedValue({ response: { data: { detail: 'סוג קובץ לא נתמך' } } })
    fireEvent.drop(screen.getByRole('region', { name: 'מסמכים' }), { dataTransfer: { files: [file('x.exe')] } })
    expect(await screen.findByRole('alert')).toHaveTextContent('סוג קובץ לא נתמך')
    expect(screen.getByRole('button', { name: 'אישור.pdf' })).toBeInTheDocument()
  })

  it('marks a missing document, with the texts and the chooser its owner decides', async () => {
    source.list.mockResolvedValue([])
    const ref = createRef<EntityDocumentsHandle>()
    render(<EntityDocuments ref={ref} source={source} canChange missing title="מסמכי שלב" missingText="חסר אישור בודק" />)
    expect(await screen.findByText('חסר אישור בודק')).toBeInTheDocument()
    const click = vi.spyOn(screen.getByLabelText('בחירת קבצים: מסמכי שלב'), 'click')
    ref.current?.pickFiles()
    expect(click).toHaveBeenCalled()
  })
})
