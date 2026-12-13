import { createSlice, createAsyncThunk, PayloadAction } from '@reduxjs/toolkit'
import api from '../../lib/api'

export interface Permission {
  resource_type: string
  action: string
  source: string
  resource_id?: string
  effect?: string
}

/** A project-scoped IAM role (e.g. ProjectManager), including the one the server derives
 * from projects.manager_id. */
export interface ProjectRoleAssignment {
  project_id: number
  role: string
}

interface PermissionsState {
  permissions: Permission[]
  /** The user's project roles; optional so stores built without it (tests) still work. */
  projectRoles?: ProjectRoleAssignment[]
  loading: boolean
  loaded: boolean
  error: string | null
}

const initialState: PermissionsState = {
  permissions: [],
  projectRoles: [],
  loading: false,
  loaded: false,
  error: null,
}

interface LoadedPermissions {
  permissions: Permission[]
  projectRoles: ProjectRoleAssignment[]
}

export const fetchUserPermissions = createAsyncThunk(
  'permissions/fetchUserPermissions',
  async (userId: number): Promise<LoadedPermissions> => {
    const { data } = await api.get<Permission[] | { permissions: Permission[]; project_roles?: ProjectRoleAssignment[] }>(
      `/iam/users/${userId}/permissions`
    )
    // Backend may return either a direct array or an object with a .permissions field
    if (Array.isArray(data)) {
      return { permissions: data, projectRoles: [] }
    }
    return { permissions: data.permissions ?? [], projectRoles: data.project_roles ?? [] }
  }
)

const permissionsSlice = createSlice({
  name: 'permissions',
  initialState,
  reducers: {
    clearPermissions(state) {
      state.permissions = []
      state.projectRoles = []
      state.loaded = false
      state.error = null
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchUserPermissions.pending, (state) => {
        state.loading = true
        state.error = null
      })
      .addCase(fetchUserPermissions.fulfilled, (state, action: PayloadAction<LoadedPermissions>) => {
        state.permissions = action.payload.permissions
        state.projectRoles = action.payload.projectRoles
        state.loading = false
        state.loaded = true
      })
      .addCase(fetchUserPermissions.rejected, (state, action) => {
        state.loading = false
        state.error = action.error.message ?? 'Failed to load permissions'
      })
  },
})

export const { clearPermissions } = permissionsSlice.actions
export default permissionsSlice.reducer

/**
 * Factory selector — returns whether the current user has (action, resource) access.
 * Admin users always return true. Non-admins are checked against the loaded permissions.
 */
export const selectCanAccess =
  (action: string, resource: string) =>
  (state: { auth: { me: { role: string } | null }; permissions: PermissionsState }): boolean => {
    if (state.auth.me?.role === 'Admin') return true
    const perms = state.permissions.permissions
    return perms.some(
      p => p.resource_type === resource && p.action === action
    )
  }

/**
 * Returns true if the user has ANY non-denied permission for the given resource type.
 * Admin always returns true. Non-admins must have at least one allow entry for the resource.
 */
export const selectHasAnyAccess =
  (resource: string) =>
  (state: { auth: { me: { role: string } | null }; permissions: PermissionsState }): boolean => {
    if (state.auth.me?.role === 'Admin') return true
    const perms = state.permissions.permissions
    return perms.some(p => p.resource_type === resource)
  }

/** True when the user holds the project role in at least one project. */
export const selectHasProjectRole =
  (role: string) =>
  (state: { permissions: PermissionsState }): boolean =>
    (state.permissions.projectRoles ?? []).some(r => r.role === role)

/** Shared empty list, so selectors return a stable value when roles are missing. */
export const NO_PROJECT_ROLES: ProjectRoleAssignment[] = []
