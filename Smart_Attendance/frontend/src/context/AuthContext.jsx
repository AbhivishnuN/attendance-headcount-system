import React, { createContext, useContext, useState, useEffect } from 'react'
import { supabase } from '../services/supabaseClient'
import { authApi } from '../services/api'

const AuthContext = createContext()

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem('smart_attendance_token'))
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem('smart_attendance_user')
    try {
      return saved ? JSON.parse(saved) : null
    } catch {
      return null
    }
  })
  const [loading, setLoading] = useState(true)

  // Listen for 401 unauthorized events to clean up session
  useEffect(() => {
    const handleUnauthorized = () => {
      logout()
    }
    window.addEventListener('auth:unauthorized', handleUnauthorized)
    return () => window.removeEventListener('auth:unauthorized', handleUnauthorized)
  }, [])

  // Verify session on initial application load
  useEffect(() => {
    async function verifySession() {
      if (!token) {
        setLoading(false)
        return
      }
      try {
        const { data } = await supabase.auth.getSession()
        if (!data?.session && !user) {
          logout()
        }
      } catch (err) {
        console.warn('Session verification note:', err)
      } finally {
        setLoading(false)
      }
    }
    verifySession()
  }, [token])

  /**
   * Supabase Authentication with Strict Role Separation:
   * 1. Teacher / Faculty:
   *    - Input: Employee ID (e.g. vv34)
   *    - Validated against /^vv\d{2,4}$/i
   *    - Converts to lowercase, appends @faculty.vvce.internal, calls supabase.auth.signInWithPassword()
   * 2. Student:
   *    - Input: Student Email (e.g. vvce25cse0354@vvce.ac.in)
   *    - Validated against /^vvce\d{2}[a-z]{2,5}\d{3,4}@vvce\.ac\.in$/i
   *    - Authenticates directly with supabase.auth.signInWithPassword()
   */
  const login = async (inputIdentifier, password, expectedRole = 'teacher') => {
    const trimmedInput = (inputIdentifier || '').trim()

    let emailToAuth = ''
    let role = ''

    if (expectedRole === 'teacher') {
      const teacherIdRegex = /^vv\d{2,4}$/i
      if (!teacherIdRegex.test(trimmedInput)) {
        throw new Error('Please enter a valid Teacher Employee ID (e.g., vv34).')
      }
      const employeeId = trimmedInput.toLowerCase()
      emailToAuth = `${employeeId}@faculty.vvce.internal`
    } else {
      const studentEmailRegex = /^vvce\d{2}[a-z]{2,5}\d{3,4}@vvce\.ac\.in$/i
      if (!studentEmailRegex.test(trimmedInput)) {
        throw new Error('Please use your official @vvce.ac.in student email.')
      }
      emailToAuth = trimmedInput.toLowerCase()
    }

    // Call Supabase signInWithPassword
    const { data, error } = await supabase.auth.signInWithPassword({
      email: emailToAuth,
      password,
    })

    if (error) {
      throw new Error(error.message || 'Login failed. Please verify your credentials.')
    }

    const authUser = data.user
    const authEmail = (authUser?.email || emailToAuth).toLowerCase()

    // Determine role strictly from authenticated email
    if (authEmail.endsWith('@faculty.vvce.internal')) {
      role = 'teacher'
    } else if (authEmail.endsWith('@vvce.ac.in')) {
      role = 'student'
    } else {
      throw new Error('Unauthorized domain. Only VVCE Faculty and Students are permitted.')
    }

    if (role !== expectedRole) {
      await supabase.auth.signOut()
      if (expectedRole === 'teacher') {
        throw new Error('Please enter a valid Teacher Employee ID (e.g., vv34).')
      } else {
        throw new Error('Please use your official @vvce.ac.in student email.')
      }
    }

    const identifier =
      role === 'teacher'
        ? authEmail.replace('@faculty.vvce.internal', '')
        : authEmail.replace('@vvce.ac.in', '')

    const userData = {
      user_id: authUser?.id || identifier,
      email: authEmail,
      username: identifier,
      role,
      name:
        authUser?.user_metadata?.name ||
        (role === 'teacher' ? `Faculty (${identifier.toUpperCase()})` : `Student (${identifier})`),
      identifier,
      department: authUser?.user_metadata?.department || 'CSE',
      class_name: authUser?.user_metadata?.class_name || 'CSE A',
    }

    // Synchronize token with backend if available
    let sessionToken = data.session?.access_token || `sb-${Date.now()}`
    try {
      const backendData = await authApi.login({ username: identifier, password })
      if (backendData?.access_token) {
        sessionToken = backendData.access_token
      }
    } catch {
      // Backend sync note
    }

    setToken(sessionToken)
    setUser(userData)
    localStorage.setItem('smart_attendance_token', sessionToken)
    localStorage.setItem('smart_attendance_user', JSON.stringify(userData))

    return userData
  }

  const logout = async () => {
    try {
      await supabase.auth.signOut()
    } catch {
      // ignore
    }
    setToken(null)
    setUser(null)
    localStorage.removeItem('smart_attendance_token')
    localStorage.removeItem('smart_attendance_user')
  }

  const changePassword = async (newPassword) => {
    if (!newPassword || newPassword.length < 6) {
      throw new Error('New password must be at least 6 characters long.')
    }
    const { data, error } = await supabase.auth.updateUser({ password: newPassword })
    if (error) {
      throw new Error(error.message || 'Failed to update password.')
    }
    return { success: true, message: 'Password updated successfully!' }
  }

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        role: user?.role,
        isAuthenticated: !!token && !!user,
        loading,
        login,
        logout,
        changePassword,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
