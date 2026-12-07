import api from './api'
import type { Building, BuildingCreate, BuildingListItem, BuildingUpdate } from '../types/api'

/**
 * Building management inside a parent project (/projects/{projectId}/buildings).
 *
 * The only place buildings are created and edited. Lists every building of the
 * project, shown at the reception desk or not. There is no delete.
 */
export class ProjectBuildingsAPI {
  private static base(projectId: number): string {
    return `/projects/${projectId}/buildings`
  }

  static async list(projectId: number): Promise<BuildingListItem[]> {
    const { data } = await api.get<BuildingListItem[]>(ProjectBuildingsAPI.base(projectId))
    return data
  }

  static async create(projectId: number, payload: BuildingCreate): Promise<Building> {
    const { data } = await api.post<Building>(ProjectBuildingsAPI.base(projectId), payload)
    return data
  }

  /** Edit details / desk visibility. The building's project is fixed and never sent. */
  static async update(projectId: number, buildingId: number, changes: BuildingUpdate): Promise<Building> {
    const { data } = await api.put<Building>(`${ProjectBuildingsAPI.base(projectId)}/${buildingId}`, changes)
    return data
  }
}

/** A Hebrew message for a building API error (409 duplicate name, 404, 400 rule, 403). */
export function buildingErrorMessage(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
  const detail = response?.data?.detail
  if (typeof detail === 'string') return detail
  switch (response?.status) {
    case 409:
      return 'כבר קיים בפרויקט זה בניין או אזור בשם הזה'
    case 404:
      return 'הבניין או הפרויקט לא נמצאו'
    case 403:
      return 'אין לך הרשאה לנהל בניינים'
    default:
      return 'שמירת הבניין נכשלה'
  }
}

export default ProjectBuildingsAPI
