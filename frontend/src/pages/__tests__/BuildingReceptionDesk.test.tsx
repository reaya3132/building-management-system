/**
 * Tests for the Building Reception Desk page.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { BrowserRouter } from 'react-router-dom'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'
import BuildingReceptionDesk from '../BuildingReceptionDesk'
import buildingReception from '../../store/slices/buildingReceptionSlice'
import auth from '../../store/slices/authSlice'

const buildingListItem = {
  id: 1,
  name: 'בניין A',
  address: 'יערות ישראל, מודיעין',
  compound_name: 'מתחם יערות',
  project_id: 5,
  floors_count: 1,
  units_per_floor: 2,
  has_common_areas: false,
  created_at: '2024-01-01T00:00:00',
  apartments_count: 2,
}

const building = {
  ...buildingListItem,
  apartments: [
    {
      id: 11,
      building_id: 1,
      floor: 1,
      unit_number: '101',
      label: null,
      is_common_area: false,
      created_at: '2024-01-01T00:00:00',
      current_tenant: {
        id: 71,
        apartment_id: 11,
        name: 'דייר נוכחי',
        phone: null,
        email: null,
        move_in_date: null,
        move_out_date: null,
        is_current: true,
        created_at: '2024-01-01T00:00:00',
      },
      has_active_client_visit: true,
      keys_count: 0,
      keys_in_desk_count: 0,
      keys_out_count: 0,
      vehicles_count: 0,
      pending_deliveries_count: 0,
      open_tasks_count: 0,
      technicians_inside_count: 0,
    },
  ],
}

// Full ApartmentDetail returned when the side panel opens. Occupancy reads
// מאוכלסת because a client is currently present (הגעת לקוחות), which the לקוחות
// tab also lists.
const apartmentDetail = {
  ...building.apartments[0],
  has_active_client_visit: true,
  tenants: [building.apartments[0].current_tenant],
  keys: [],
  vehicles: [],
  deliveries: [],
  technician_visits: [],
  client_visits: [
    {
      id: 91,
      apartment_id: 11,
      name: 'לקוח בדיקה',
      arrived_at: '2026-07-13T09:00:00',
      expected_until: null,
      note: null,
      status: 'present',
      left_at: null,
      created_at: '2026-07-13T09:00:00',
    },
  ],
  activities: [],
  shared_documents: [],
}

// Mock the transport layer so the slice thunks resolve without real HTTP.
vi.mock('../../lib/buildingReceptionApi', () => {
  const api = {
    listBuildings: vi.fn(),
    getBuilding: vi.fn(),
    getApartment: vi.fn(),
    listApartmentTasks: vi.fn(),
    listApartmentArchivedTasks: vi.fn(),
    listTaskAssignees: vi.fn(),
    createTask: vi.fn(),
    listProjects: vi.fn(),
  }
  return { default: api, BuildingReceptionAPI: api }
})

import BuildingReceptionAPI from '../../lib/buildingReceptionApi'

const mockedApi = BuildingReceptionAPI as unknown as {
  listBuildings: ReturnType<typeof vi.fn>
  getBuilding: ReturnType<typeof vi.fn>
  getApartment: ReturnType<typeof vi.fn>
  listApartmentTasks: ReturnType<typeof vi.fn>
  listTaskAssignees: ReturnType<typeof vi.fn>
  createTask: ReturnType<typeof vi.fn>
  listProjects: ReturnType<typeof vi.fn>
}

const renderPage = (role: 'Admin' | 'Member' = 'Admin') => {
  const store = configureStore({
    reducer: { buildingReception, auth },
    preloadedState: {
      auth: {
        token: 'test-token',
        loading: false,
        error: null,
        registered: false,
        me: {
          id: 1,
          email: 'user@test.com',
          full_name: 'Test User',
          role,
          is_active: true,
        },
        requiresPasswordChange: false,
      },
    },
  })
  return render(
    <Provider store={store}>
      <BrowserRouter>
        <BuildingReceptionDesk />
      </BrowserRouter>
    </Provider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mockedApi.listProjects.mockResolvedValue([
    { id: 5, name: 'בדיקה', description: null, created_at: '2024-01-01T00:00:00', buildings_count: 1 },
  ])
  mockedApi.listBuildings.mockResolvedValue([buildingListItem])
  mockedApi.getBuilding.mockResolvedValue(building)
  mockedApi.getApartment.mockResolvedValue(apartmentDetail)
  mockedApi.listApartmentTasks.mockResolvedValue([])
  mockedApi.listTaskAssignees.mockResolvedValue([])
})

describe('BuildingReceptionDesk', () => {
  it('renders the desk header and building overview', async () => {
    renderPage()
    expect(screen.getByText('דלפק הבניין')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByText(/מבט-על מתחם/)).toBeInTheDocument()
    })
    expect(mockedApi.listBuildings).toHaveBeenCalled()
  })

  it('clears the building grid when an empty project is selected', async () => {
    mockedApi.listProjects.mockResolvedValue([
      { id: 5, name: 'בדיקה', description: null, created_at: '2024-01-01T00:00:00', buildings_count: 1 },
      { id: 6, name: 'ריק', description: null, created_at: '2024-01-01T00:00:00', buildings_count: 0 },
    ])
    renderPage()
    // The first project (with the building) is selected by default and opens it.
    await waitFor(() => expect(mockedApi.getBuilding).toHaveBeenCalled())
    await screen.findByText(/מבט-על מתחם/)

    fireEvent.click(screen.getByText('ריק'))

    await waitFor(() => {
      expect(screen.getByText('אין בניינים להצגה בפרויקט זה.')).toBeInTheDocument()
    })
  })

  it.each(['Admin', 'Member'] as const)(
    'offers no project/building create, edit or delete controls at the desk (%s)',
    async (role) => {
      renderPage(role)
      await waitFor(() => expect(mockedApi.getBuilding).toHaveBeenCalled())
      await screen.findByText(/מבט-על מתחם/)

      // Projects and buildings are managed in the projects area only.
      expect(screen.queryByText('בניין')).not.toBeInTheDocument()
      expect(screen.queryByText('פרויקט')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /מחיקת הבניין/ })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /מחיקת פרויקט/ })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /עריכת פרויקט/ })).not.toBeInTheDocument()
      expect(screen.queryByText(/בניינים ישנים ללא פרויקט/)).not.toBeInTheDocument()
    },
  )

  it('shows client-driven occupancy and the לקוחות tab in the apartment panel', async () => {
    renderPage()
    await waitFor(() => expect(mockedApi.getBuilding).toHaveBeenCalled())

    // Open the apartment side panel.
    fireEvent.click(await screen.findByText('דירה 101'))
    await waitFor(() => expect(mockedApi.getApartment).toHaveBeenCalledWith(11))

    // Occupancy is driven by client presence (הגעת לקוחות). Both the grid tile
    // and the panel badge read מאוכלסת while a client is in the apartment.
    const occupied = await screen.findAllByText('מאוכלסת')
    expect(occupied.length).toBeGreaterThan(0)

    // The הגעת לקוחות tab lists the present client.
    fireEvent.click(screen.getAllByText('הגעת לקוחות')[0])
    expect(await screen.findByText('לקוח בדיקה')).toBeInTheDocument()
    expect(screen.getByText('יציאה מיידית')).toBeInTheDocument()
  })
})
