import React, { useState, useEffect, useCallback, useRef } from 'react'
import {
  CheckCircle2,
  XCircle,
  Clock,
  Wifi,
  WifiOff,
  Scan,
  Edit3,
  Camera,
  Video,
  VideoOff,
  Aperture,
  AlertCircle,
  ShieldAlert,
  FileText,
  User,
  Settings,
  GraduationCap,
  RefreshCw,
  Copy,
  Download,
  ChevronRight,
  Layers,
  Activity,
  Building,
  IdCard,
  PlayCircle,
  Users,
  KeyRound,
  Link,
  Unlink,
  Globe,
  Eye,
  EyeOff,
  Info,
  Search,
  Save,
  CheckSquare,
  Calendar,
} from 'lucide-react'
import Header from '../components/Header'
import Sidebar from '../components/Sidebar'
import StatCard from '../components/StatCard'
import StatusBadge from '../components/StatusBadge'
import DataTable from '../components/DataTable'
import Toast from '../components/Toast'
import Loading from '../components/Loading'
import EmptyState from '../components/EmptyState'
import ConfirmDialog from '../components/ConfirmDialog'
import ChangePasswordModal from '../components/ChangePasswordModal'
import { teacherApi } from '../services/api'
import { useAuth } from '../context/AuthContext'
import { supabase, supabaseClient } from '../services/supabaseClient'
import studentsData from '../data_of_students/studentsData.json'

function fmtDate(iso) {
  if (!iso) return 'N/A'
  return new Date(iso).toLocaleDateString()
}
function fmtTime(iso) {
  if (!iso) return 'N/A'
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}
function fmtDateTime(iso) {
  if (!iso) return 'N/A'
  return `${fmtDate(iso)} ${fmtTime(iso)}`
}

const DEFAULT_CLASSES = [
  { id: 2, name: 'CSE A' },
  { id: 3, name: 'CSE B' },
  { id: 4, name: 'CSE C' },
  { id: 5, name: 'CSE D' },
  { id: 6, name: 'CSE E' },
  { id: 7, name: 'CSE F' },
  { id: 8, name: 'CSE G' },
  { id: 9, name: 'CSE H' },
  { id: 10, name: 'CSE I' },
  { id: 11, name: 'CSE J' },
  { id: 12, name: 'CSE K' },
  { id: 13, name: 'CSE L' },
]

const DEFAULT_SUBJECTS = [
  { id: 5, code: '1BITMA301', name: 'Mathematics-III for IT Stream' },
  { id: 6, code: '1BCSDS302', name: 'Data Structures' },
  { id: 7, code: '1BCSOS303', name: 'Operating System' },
  { id: 8, code: '1BCSCO304', name: 'Computer Organization' },
  { id: 9, code: '1BCSDL305', name: 'Data Structures Laboratory' },
  { id: 10, code: '1BCSEL306', name: 'Embedded IoT Laboratory' },
  { id: 11, code: '1BCSOO307', name: 'Object Oriented Programming with Java' },
  { id: 12, code: '1BUHVK308', name: 'Universal Human Values' },
  { id: 13, code: 'MNC1BNSSK301 / 1BNCCK301 / 1BPHEK301', name: 'NSS / NCC / Physical Education (PE)' },
  { id: 14, code: 'IBMADS301', name: 'Additional Mathematics / Bridge Course' },
  { id: 15, code: 'YOGA', name: 'Yoga' },
]

const SECTION_OPTIONS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L']

function buildSectionRoster(sectionKey) {
  const list = studentsData?.[sectionKey] || []
  return list.map((stu) => ({
    slNo: stu.slNo,
    rollNo: stu.rollNo,
    usn: stu.usn,
    name: stu.name,
    status: 'PRESENT',
  }))
}

function getTodayDateString() {
  return new Date().toLocaleDateString('en-CA')
}

export default function TeacherDashboard() {
  const { user } = useAuth()
  const [activeTab, setActiveTab] = useState('dashboard')
  const [passwordModalOpen, setPasswordModalOpen] = useState(false)
  const [toast, setToast] = useState(null)
  const showToast = (message, type = 'success') => setToast({ message, type })

  // ─── Active Session (shared) ─────────────────────────────
  const [activeSession, setActiveSession] = useState(() => {
    try {
      const saved = localStorage.getItem('smart_attendance_active_session')
      return saved ? JSON.parse(saved) : null
    } catch {
      return null
    }
  })
  const [sessionLoading, setSessionLoading] = useState(true)

  const fetchActiveSession = useCallback(async () => {
    try {
      const data = await teacherApi.getActiveSession()
      const sess = data.active ? data.session : null
      setActiveSession(sess)
      if (sess) {
        localStorage.setItem('smart_attendance_active_session', JSON.stringify(sess))
      } else {
        localStorage.removeItem('smart_attendance_active_session')
      }
    } catch (err) {
      console.error('fetchActiveSession error:', err)
    } finally {
      setSessionLoading(false)
    }
  }, [])

  useEffect(() => { fetchActiveSession() }, [fetchActiveSession])

  // ─── DASHBOARD & VERIFICATION ────────────────────────────
  const [dashStats, setDashStats] = useState(null)
  const [dashLoading, setDashLoading] = useState(false)
  const [verifData, setVerifData] = useState({
    scanned: 0,
    headcount: 0,
    sessionInfo: null,
    hasData: false,
    status: 'AWAITING_DATA',
    verdictTitle: 'Awaiting Data',
    verdictMessage: 'Start a session, scan student IDs, and capture a camera headcount to see live verification results.',
    reportReady: false,
    lastVerifiedAt: null,
    source: null,
  })
  const [verifLoading, setVerifLoading] = useState(false)
  const [downloadingVerifiedCsv, setDownloadingVerifiedCsv] = useState(false)

  const fetchDashboardStats = useCallback(async () => {
    setDashLoading(true)
    try {
      const [sessions, activeData] = await Promise.all([
        teacherApi.getAllSessions().catch(() => []),
        teacherApi.getActiveSession().catch(() => ({ active: false })),
      ])
      const todaySessions = (sessions || []).filter((s) =>
        s.start_time && new Date(s.start_time).toDateString() === new Date().toDateString()
      )
      const currentActive = activeData?.active ? activeData.session : null
      setDashStats({
        totalSessions: (sessions || []).length,
        todaySessions: todaySessions.length,
        activeSessions: activeData?.active ? 1 : 0,
        session: currentActive,
      })
      if (currentActive) {
        setActiveSession(currentActive)
      }
      return { sessions, currentActive }
    } catch (err) {
      showToast(err.message || 'Failed to load dashboard.', 'error')
      return null
    } finally {
      setDashLoading(false)
    }
  }, [])

  const fetchVerificationData = useCallback(async (forcedSession) => {
    setVerifLoading(true)
    try {
      let targetSession = forcedSession || activeSession
      if (!targetSession) {
        const activeRes = await teacherApi.getActiveSession().catch(() => ({ active: false }))
        if (activeRes?.active && activeRes?.session) {
          targetSession = activeRes.session
          setActiveSession(activeRes.session)
        } else {
          const allSessions = await teacherApi.getAllSessions().catch(() => [])
          if (allSessions && allSessions.length > 0) {
            const sorted = [...allSessions].sort((a, b) => {
              const tb = b.start_time ? new Date(b.start_time).getTime() : 0
              const ta = a.start_time ? new Date(a.start_time).getTime() : 0
              return tb - ta || b.id - a.id
            })
            targetSession = sorted[0]
          }
        }
      }

      // Primary source: FastAPI Dashboard Summary synced with YOLO26 analysis
      const summary = await teacherApi.getDashboardSummary(targetSession?.id).catch(() => null)
      if (summary) {
        const scanned = summary.scanned_id_count ?? 0
        const headcount = summary.latest_headcount ?? 0
        const sessionObj = targetSession || (summary.session_id
          ? { id: summary.session_id, subject_name: summary.subject_name, class_name: summary.class_name }
          : null)
        setVerifData({
          scanned,
          headcount,
          sessionInfo: sessionObj,
          hasData: Boolean(summary.has_verification || scanned > 0 || headcount > 0),
          status: summary.verification_status || 'AWAITING_DATA',
          verdictTitle: summary.verdict_title || 'Awaiting Data',
          verdictMessage: summary.verdict_message || 'Start a session, scan student IDs, and capture a camera headcount to see live verification results.',
          reportReady: Boolean(summary.report_ready),
          lastVerifiedAt: summary.last_verified_at || null,
          source: summary.source || null,
        })
        return
      }

      if (!targetSession?.id) {
        setVerifData({
          scanned: 0,
          headcount: 0,
          sessionInfo: null,
          hasData: false,
          status: 'AWAITING_DATA',
          verdictTitle: 'Awaiting Data',
          verdictMessage: 'Start a session, scan student IDs, and capture a camera headcount to see live verification results.',
          reportReady: false,
          lastVerifiedAt: null,
          source: null,
        })
        return
      }

      const [attData, hcList] = await Promise.all([
        teacherApi.getSessionAttendance(targetSession.id).catch(() => null),
        teacherApi.getHeadcountHistory().catch(() => []),
      ])
      const scanned = attData ? (attData.present_count ?? attData.total_marked ?? 0) : 0
      let headcount = 0
      if (hcList && hcList.length > 0) {
        const sessionHcs = hcList.filter((h) => h.session_id === targetSession.id)
        const latestHc = sessionHcs.length > 0
          ? sessionHcs.sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp))[0]
          : hcList[0]
        if (latestHc) headcount = latestHc.detected_count ?? 0
      }

      setVerifData({
        scanned,
        headcount,
        sessionInfo: targetSession,
        hasData: (scanned > 0 || headcount > 0),
        status: null,
        verdictTitle: null,
        verdictMessage: null,
        reportReady: (scanned > 0 || headcount > 0) && headcount === scanned,
        lastVerifiedAt: null,
        source: null,
      })
    } catch (err) {
      console.warn('Verification data fetch warning:', err)
    } finally {
      setVerifLoading(false)
    }
  }, [activeSession])

  const handleDownloadVerifiedReport = async (sessionId) => {
    const targetId = sessionId || verifData.sessionInfo?.id || activeSession?.id
    if (!targetId) {
      showToast('No attendance session available to download.', 'warning')
      return
    }
    setDownloadingVerifiedCsv(true)
    try {
      const csvText = await teacherApi.downloadSessionReportCsv(targetId)
      const filename = `verified_attendance_session_${targetId}.csv`
      const blob = new Blob([csvText], { type: 'text/csv;charset=utf-8;' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
      showToast(`Downloaded ${filename}`, 'success')
    } catch (err) {
      showToast(err.message || 'Failed to download attendance report.', 'error')
    } finally {
      setDownloadingVerifiedCsv(false)
    }
  }

  useEffect(() => {
    if (activeTab !== 'dashboard') return
    fetchDashboardStats()
    fetchVerificationData()

    // 10s automatic live polling
    const interval = setInterval(() => {
      fetchVerificationData()
    }, 10000)

    // Supabase Realtime channel subscription
    let channel = null
    try {
      channel = supabaseClient
        .channel('attendance_verification_realtime')
        .on('postgres_changes', { event: '*', schema: 'public' }, () => {
          fetchVerificationData()
        })
        .subscribe()
    } catch (err) {
      // ignore
    }

    return () => {
      clearInterval(interval)
      if (channel) supabaseClient.removeChannel(channel).catch(() => {})
    }
  }, [activeTab, fetchDashboardStats, fetchVerificationData])

  // ─── START SESSION ───────────────────────────────────────
  const [classes, setClasses] = useState(DEFAULT_CLASSES)
  const [subjects, setSubjects] = useState(DEFAULT_SUBJECTS)
  const [sessionForm, setSessionForm] = useState({ class_id: '', subject_id: '', room_no: '' })
  const [startingSession, setStartingSession] = useState(false)
  const [endingSession, setEndingSession] = useState(false)

  useEffect(() => {
    if (activeTab !== 'start_session') return
    Promise.all([teacherApi.getClasses(), teacherApi.getSubjects()])
      .then(([cls, subs]) => {
        if (cls && cls.length > 0) setClasses(cls)
        if (subs && subs.length > 0) setSubjects(subs)
      })
      .catch((err) => {
        console.warn('Could not load classes/subjects from API, using default list:', err)
      })
  }, [activeTab])

  const handleStartSession = async () => {
    if (!sessionForm.class_id || !sessionForm.subject_id) {
      showToast('Please select both a Class and a Subject.', 'warning')
      return
    }
    setStartingSession(true)
    try {
      const res = await teacherApi.startSession({
        class_id: parseInt(sessionForm.class_id, 10),
        subject_id: parseInt(sessionForm.subject_id, 10),
        room_no: sessionForm.room_no || 'Lab-IoT-1',
      })
      if (res?.session) {
        setActiveSession(res.session)
        localStorage.setItem('smart_attendance_active_session', JSON.stringify(res.session))
      }
      showToast(`Session #${res.session_id} started!`, 'success')
      await fetchActiveSession()
      fetchVerificationData(res?.session)
    } catch (err) {
      showToast(err.message || 'Failed to start session.', 'error')
    } finally {
      setStartingSession(false)
    }
  }

  const [completingSensor, setCompletingSensor] = useState(false)

  const handleEndSession = async () => {
    if (!activeSession) return
    setEndingSession(true)
    try {
      await teacherApi.endSession(activeSession.id)
      showToast('Session ended successfully.', 'success')
      setActiveSession(null)
      localStorage.removeItem('smart_attendance_active_session')
      await fetchActiveSession()
    } catch (err) {
      showToast(err.message || 'Failed to end session.', 'error')
    } finally {
      setEndingSession(false)
    }
  }

  const handleCompleteSensorAttendance = async () => {
    if (!activeSession) {
      showToast('No active attendance session found.', 'warning')
      return
    }
    setCompletingSensor(true)
    try {
      // Stop any active camera stream / background headcount timer cleanly
      if (cameraStream) {
        cameraStream.getTracks().forEach((track) => track.stop())
        setCameraStream(null)
      }
      if (videoRef.current) {
        videoRef.current.srcObject = null
      }
      if (isCctvConnected) {
        setIsCctvConnected(false)
        setCctvStreamUrl('')
      }
      setIsCameraActive(false)

      const secFromSession = (activeSession.section || activeSession.class_name || 'A')
        .replace(/^CSE\s*/i, '')
        .trim()
        .toUpperCase()
      const fallbackRoster = SECTION_OPTIONS.includes(secFromSession)
        ? buildSectionRoster(secFromSession)
        : []

      const res = await teacherApi.completeSensorAttendance(activeSession.id, {
        roster: fallbackRoster,
      })

      setActiveSession(null)
      localStorage.removeItem('smart_attendance_active_session')
      setAttendanceRecords([])

      if (res?.report) {
        const repKey = res.report.report_key || `${res.report.report_type}-${res.report.id}`
        setGeneratedReports((prev) => [
          res.report,
          ...prev.filter((r) => (r.report_key || `${r.report_type}-${r.id}`) !== repKey),
        ])
        setSelectedGeneratedId(repKey)
      }

      setActiveReportSubTab('all')
      setActiveTab('reports')
      showToast('Attendance completed! Report generated and ready to download.', 'success')
      fetchActiveSession()
      fetchGeneratedReports()
    } catch (err) {
      showToast(err.message || 'Failed to complete sensor attendance.', 'error')
    } finally {
      setCompletingSensor(false)
    }
  }

  // ─── ATTENDANCE TABLE ────────────────────────────────────
  const [attendanceRecords, setAttendanceRecords] = useState([])
  const [allAttendanceRecords, setAllAttendanceRecords] = useState([])
  const [attendanceSessionOptions, setAttendanceSessionOptions] = useState([])
  const [attendanceSessionFilter, setAttendanceSessionFilter] = useState('active')
  const [attendanceSearch, setAttendanceSearch] = useState('')
  const [attendanceLoading, setAttendanceLoading] = useState(false)
  const [newRowId, setNewRowId] = useState(null)
  const [scanInput, setScanInput] = useState('')
  const [scanning, setScanning] = useState(false)

  const fetchAttendance = useCallback(async (silent = false) => {
    if (!silent) setAttendanceLoading(true)
    try {
      const [sessionAtt, allAtt, sessionsList] = await Promise.all([
        activeSession?.id ? teacherApi.getSessionAttendance(activeSession.id).catch(() => null) : Promise.resolve(null),
        teacherApi.getAllAttendance().catch(() => null),
        teacherApi.getAllSessions().catch(() => []),
      ])
      setAttendanceRecords(sessionAtt?.records || [])
      if (allAtt?.records) {
        setAllAttendanceRecords(allAtt.records)
      }
      if (Array.isArray(sessionsList)) {
        setAttendanceSessionOptions(sessionsList)
      }
    } catch (err) {
      showToast(err.message || 'Failed to load attendance.', 'error')
    } finally {
      if (!silent) setAttendanceLoading(false)
    }
  }, [activeSession])

  useEffect(() => {
    if (activeTab !== 'attendance_table') return
    fetchAttendance()
    if (!activeSession?.id) return
    const interval = setInterval(() => {
      fetchAttendance(true)
    }, 4000)
    return () => clearInterval(interval)
  }, [activeTab, activeSession, fetchAttendance])

  const handleSimulateScan = async () => {
    if (!scanInput.trim()) { showToast('Enter a Roll No or Card UID.', 'warning'); return }
    if (!activeSession) { showToast('No active session. Start one first.', 'error'); return }
    setScanning(true)
    try {
      const res = await teacherApi.processScan({ student_id: scanInput.trim(), session_id: activeSession.id })
      if (res.status === 'TEACHER_DETECTED') {
        showToast(res.message, 'warning')
      } else {
        showToast(`✓ ${res.record.name} marked PRESENT`, 'success')
        setNewRowId(res.record.record_id)
        setTimeout(() => setNewRowId(null), 3000)
      }
      setScanInput('')
      await fetchAttendance()
      fetchVerificationData()
    } catch (err) {
      showToast(err.message || 'Scan failed.', 'error')
    } finally {
      setScanning(false)
    }
  }

  const attendanceColumns = [
    { header: 'Student Name', key: 'name', render: (r) => <strong>{r.name || 'Unknown'}</strong> },
    {
      header: 'Roll / USN',
      key: 'usn',
      render: (r) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.825rem' }}>
          {r.usn || r.roll_no || r.card_id || '—'}
        </span>
      ),
    },
    {
      header: 'RFID UID',
      key: 'rfid_uid',
      render: (r) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.775rem', color: 'var(--text-muted)' }}>
          {r.rfid_uid || r.card_id || '—'}
        </span>
      ),
    },
    {
      header: 'Subject / Session',
      key: 'subject_name',
      render: (r) => (
        <span style={{ fontSize: '0.825rem', color: 'var(--text-secondary)' }}>
          {r.subject_name || activeSession?.subject_name || 'Session'}
          {r.session_id ? ` (#${r.session_id})` : activeSession?.id ? ` (#${activeSession.id})` : ''}
        </span>
      ),
    },
    {
      header: 'Scan Time',
      key: 'timestamp',
      render: (r) => (
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.8rem' }}>
          {r.timestamp ? fmtDateTime(r.timestamp) : '—'}
        </span>
      ),
    },
    { header: 'Status', key: 'status', render: (r) => <StatusBadge status={r.status} /> },
    {
      header: 'Method',
      key: 'scan_method',
      render: (r) => {
        const isHw = r.method_label === 'RFID' || r.scan_method === 'RFID_CARD' || r.scan_method === 'STM32_SERIAL'
        return (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.3rem',
              fontSize: '0.72rem',
              fontWeight: 700,
              padding: '0.2rem 0.55rem',
              borderRadius: '9999px',
              background: isHw ? 'rgba(6, 182, 212, 0.12)' : 'var(--bg-hover)',
              color: isHw ? '#0891b2' : 'var(--text-secondary)',
              border: `1px solid ${isHw ? 'rgba(6, 182, 212, 0.35)' : 'var(--border-default)'}`,
            }}
          >
            {isHw ? 'RFID' : 'Manual'}
          </span>
        )
      },
    },
  ]

  // ─── MANUAL ATTENDANCE (SECTION ROSTER) ──────────────────
  const [manualSection, setManualSection] = useState('A')
  const [manualDate, setManualDate] = useState(getTodayDateString)
  const [manualSubjectId, setManualSubjectId] = useState('')
  const [manualRoster, setManualRoster] = useState(() => buildSectionRoster('A'))
  const [manualSearch, setManualSearch] = useState('')
  const [savingManual, setSavingManual] = useState(false)
  const [manualDirty, setManualDirty] = useState(false)

  useEffect(() => {
    if (activeTab !== 'manual_attendance') return
    teacherApi.getSubjects()
      .then((subs) => {
        if (subs && subs.length > 0) setSubjects(subs)
      })
      .catch(() => {})
  }, [activeTab])

  const handleSectionChange = (nextSection) => {
    setManualSection(nextSection)
    setManualRoster(buildSectionRoster(nextSection))
    setManualSearch('')
    setManualDirty(false)
  }

  const handleResetManualRoster = () => {
    setManualRoster(buildSectionRoster(manualSection))
    setManualSearch('')
    setManualDirty(false)
  }

  const handleToggleStudentStatus = (usn, nextStatus) => {
    setManualRoster((prev) =>
      prev.map((item) =>
        item.usn === usn ? { ...item, status: nextStatus } : item
      )
    )
    setManualDirty(true)
  }

  const handleMarkAllPresent = () => {
    setManualRoster((prev) =>
      prev.map((item) => ({ ...item, status: 'PRESENT' }))
    )
    setManualDirty(true)
    showToast(`Marked all ${manualRoster.length} students in Section ${manualSection} Present.`, 'info')
  }

  const handleMarkAllAbsent = () => {
    setManualRoster((prev) =>
      prev.map((item) => ({ ...item, status: 'ABSENT' }))
    )
    setManualDirty(true)
    showToast(`Marked all ${manualRoster.length} students in Section ${manualSection} Absent.`, 'info')
  }

  const handleCompleteManualAttendance = async () => {
    if (!manualDate) {
      showToast('Please select an attendance date.', 'warning')
      return
    }
    if (manualRoster.length === 0) {
      showToast(`No students found in Section ${manualSection}.`, 'warning')
      return
    }
    setSavingManual(true)
    try {
      const selectedSub = subjects.find((s) => String(s.id) === String(manualSubjectId))
      const subjectLabel = selectedSub
        ? (selectedSub.code === selectedSub.name ? selectedSub.name : `${selectedSub.code} - ${selectedSub.name}`)
        : ''

      const res = await teacherApi.submitManualSectionAttendance({
        date: manualDate,
        section: manualSection,
        subject_id: manualSubjectId ? parseInt(manualSubjectId, 10) : null,
        subject_name: subjectLabel,
        students: manualRoster.map((item) => ({
          slNo: item.slNo,
          rollNo: item.rollNo,
          usn: item.usn,
          name: item.name,
          status: item.status,
        })),
      })

      setManualDirty(false)

      if (res?.report) {
        const repKey = res.report.report_key || `${res.report.report_type}-${res.report.id}`
        setGeneratedReports((prev) => [
          res.report,
          ...prev.filter((r) => (r.report_key || `${r.report_type}-${r.id}`) !== repKey),
        ])
        setSelectedGeneratedId(repKey)
      }

      setActiveReportSubTab('all')
      setActiveTab('reports')
      showToast('Attendance completed! Manual report generated and ready to download.', 'success')
      fetchGeneratedReports()
    } catch (err) {
      showToast(err.message || 'Failed to complete manual attendance.', 'error')
    } finally {
      setSavingManual(false)
    }
  }

  // ─── HEADCOUNT & LIVE CAMERA ─────────────────────────────
  const [hcSettings, setHcSettings] = useState(null)
  const [hcHistory, setHcHistory] = useState([])
  const [hcLoading, setHcLoading] = useState(false)
  const [runningHc, setRunningHc] = useState(false)
  const [hcResult, setHcResult] = useState(null)
  const [savingHcSettings, setSavingHcSettings] = useState(false)

  // Camera State
  const videoRef = useRef(null)
  const cctvVideoRef = useRef(null)
  const [isCameraActive, setIsCameraActive] = useState(false)
  const [cameraStream, setCameraStream] = useState(null)
  const [cameraError, setCameraError] = useState(null)
  const [snapshotPreview, setSnapshotPreview] = useState(null)
  const [cameraMode, setCameraMode] = useState('WEBCAM') // 'WEBCAM' | 'CCTV'

  // ─── CCTV Configuration State ─────────────────────────────────────────────
  const CCTV_STORAGE_KEY = 'smart_attendance_cctv_config'
  const loadCctvConfig = () => {
    try {
      const saved = localStorage.getItem(CCTV_STORAGE_KEY)
      return saved ? JSON.parse(saved) : null
    } catch { return null }
  }

  const [cctvConfig, setCctvConfig] = useState(() => {
    const saved = loadCctvConfig()
    return saved || {
      ip: '',
      port: '554',
      username: '',
      password: '',
      path: '/Streaming/Channels/101',
      protocol: 'rtsp',
    }
  })
  const [showCctvPassword, setShowCctvPassword] = useState(false)
  const [isCctvConnected, setIsCctvConnected] = useState(false)
  const [cctvStreamUrl, setCctvStreamUrl] = useState('')
  const [cctvConfigError, setCctvConfigError] = useState('')

  // Build a live preview URL from current form fields
  const buildCctvPreviewUrl = (cfg, maskPassword = true) => {
    const { ip, port, username, password, path, protocol } = cfg
    if (!ip) return ''
    const portPart = port ? `:${port}` : ''
    const pathPart = path || ''
    const credsPart =
      username
        ? `${username}:${maskPassword ? '●●●●●●' : (password || '')}@`
        : ''
    return `${protocol}://${credsPart}${ip}${portPart}${pathPart}`
  }

  const cctvPreviewUrl = buildCctvPreviewUrl(cctvConfig, true)
  const cctvActualUrl = buildCctvPreviewUrl(cctvConfig, false)

  const handleConnectCctv = () => {
    setCctvConfigError('')
    const { ip, port, path, protocol } = cctvConfig
    if (!ip.trim()) { setCctvConfigError('IP Address is required.'); return }
    if (!port.trim()) { setCctvConfigError('Port Number is required.'); return }
    if (!path.trim()) { setCctvConfigError('Channel / Stream Path is required.'); return }

    const actualUrl = buildCctvPreviewUrl(cctvConfig, false)
    localStorage.setItem(CCTV_STORAGE_KEY, JSON.stringify(cctvConfig))
    setCctvStreamUrl(actualUrl)
    setIsCctvConnected(true)
    setIsCameraActive(true)
    setCameraError(null)
    showToast('CCTV feed connected!', 'success')
  }

  const handleDisconnectCctv = () => {
    setIsCctvConnected(false)
    setIsCameraActive(false)
    setCctvStreamUrl('')
    showToast('CCTV feed disconnected.', 'info')
  }

  // Switch mode — reset state appropriately
  const handleSetCameraMode = (mode) => {
    if (mode === 'WEBCAM' && isCctvConnected) handleDisconnectCctv()
    if (mode === 'CCTV' && cameraStream) stopCamera()
    setCameraMode(mode)
    setCameraError(null)
  }

  // Start Laptop Webcam
  const startCamera = async () => {
    setCameraError(null)
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('Your browser does not support webcam access. Use Chrome, Edge, or Firefox.')
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        video: true,
        audio: false,
      })
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        videoRef.current.play().catch(e => console.log('Autoplay error:', e))
      }
      setCameraStream(stream)
      setIsCameraActive(true)
      showToast('Laptop camera opened successfully!', 'success')
    } catch (err) {
      console.error('Camera open failed:', err)
      let msg = err.message || 'Unable to open camera.'
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        msg = 'Camera permission was denied. Please allow camera access in your browser settings (click the lock/tune icon near your URL bar).'
      } else if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        msg = 'No camera found on your laptop. Please connect a webcam or check device manager.'
      } else if (err.name === 'NotReadableError' || err.name === 'TrackStartError') {
        msg = 'Camera is currently in use by another application (e.g. Zoom, Teams, or another tab). Close them and try again.'
      }
      setCameraError(msg)
      showToast('Could not open camera.', 'error')
    }
  }

  // Stop Laptop Webcam
  const stopCamera = () => {
    if (cameraStream) {
      cameraStream.getTracks().forEach((track) => track.stop())
      setCameraStream(null)
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null
    }
    setIsCameraActive(false)
    showToast('Laptop camera turned off.', 'info')
  }

  // Turn off camera cleanly when leaving headcount tab or unmounting
  useEffect(() => {
    if (activeTab !== 'headcount' && cameraStream) {
      cameraStream.getTracks().forEach((track) => track.stop())
      setCameraStream(null)
      setIsCameraActive(false)
    }
  }, [activeTab, cameraStream])

  useEffect(() => {
    return () => {
      if (cameraStream) {
        cameraStream.getTracks().forEach((track) => track.stop())
      }
    }
  }, [cameraStream])

  // Capture Snapshot from Laptop Camera and run local YOLO26 AI Headcount
  const handleCaptureAndHeadcount = async () => {
    if (!videoRef.current || !isCameraActive) {
      showToast('Please open the laptop camera before taking a snapshot.', 'warning')
      return
    }

    setRunningHc(true)
    setHcResult(null)
    try {
      // Capture current video frame onto an offscreen canvas (max width 640px) as JPEG (0.75)
      const rawW = videoRef.current.videoWidth || 640
      const rawH = videoRef.current.videoHeight || 480
      const scale = rawW > 640 ? 640 / rawW : 1
      const targetW = Math.max(1, Math.round(rawW * scale))
      const targetH = Math.max(1, Math.round(rawH * scale))
      const canvas = document.createElement('canvas')
      canvas.width = targetW
      canvas.height = targetH
      const ctx = canvas.getContext('2d')
      ctx.drawImage(videoRef.current, 0, 0, targetW, targetH)
      const dataUrl = canvas.toDataURL('image/jpeg', 0.75)
      setSnapshotPreview(dataUrl)

      // Post to reusable YOLO26 headcount endpoint (works with or without an active session)
      const res = await teacherApi.analyzeHeadcount({
        image_base64: dataUrl,
        session_id: activeSession?.id || null,
        source: 'laptop_camera',
      })
      setHcResult(res)
      if (res.annotated_image_base64) {
        setSnapshotPreview(res.annotated_image_base64)
      }

      if (res.status === 'MATCH') {
        showToast(`✓ ${res.verdict_title}: ${res.headcount} student(s) verified & report ready.`, 'success')
      } else if (res.status === 'PROXY_ALERT') {
        showToast(`⚠ ${res.verdict_title}: ${res.verdict_message}`, 'error')
      } else if (res.status === 'UNSCANNED_STUDENTS') {
        showToast(`Notice: ${res.verdict_message}`, 'warning')
      } else {
        showToast(`✓ Camera Test Complete: ${res.headcount} person(s) detected.`, 'success')
      }

      const [history, logs] = await Promise.all([
        teacherApi.getHeadcountHistory().catch(() => null),
        res.session_id ? teacherApi.getVerificationLogs().catch(() => null) : Promise.resolve(null),
      ])
      if (history) setHcHistory(history)
      if (logs) setVerificationLogs(logs)
      fetchVerificationData(activeSession)
    } catch (err) {
      showToast(err.message || 'Headcount analysis failed.', 'error')
    } finally {
      setRunningHc(false)
    }
  }

  useEffect(() => {
    if (activeTab !== 'headcount') return
    setHcLoading(true)
    Promise.all([teacherApi.getHeadcountSettings(), teacherApi.getHeadcountHistory()])
      .then(([settings, history]) => { setHcSettings(settings); setHcHistory(history) })
      .catch((err) => showToast(err.message || 'Failed to load headcount data.', 'error'))
      .finally(() => setHcLoading(false))
  }, [activeTab])

  const handleRunHeadcount = async () => {
    if (!activeSession) { showToast('No active session for headcount.', 'error'); return }
    if (cameraMode === 'CCTV' && !isCctvConnected) {
      showToast('Please connect a CCTV feed first.', 'warning'); return
    }
    setRunningHc(true); setHcResult(null)
    try {
      // For CCTV, attempt a backend headcount using the configured CCTV stream URL
      const res = await teacherApi.runHeadcount(activeSession.id)
      setHcResult(res)
      showToast(`Headcount: ${res.headcount_detected ?? res.detected_count ?? '?'} detected.`, 'success')
      const history = await teacherApi.getHeadcountHistory()
      setHcHistory(history)
      fetchVerificationData()
    } catch (err) {
      // Fallback: record a manual CCTV headcount stub with a note
      const stubResult = {
        detected_count: 0,
        expected_count: 0,
        headcount_detected: 0,
        status: 'CCTV_PENDING',
        timestamp: new Date().toISOString(),
        note: 'CCTV headcount requires backend OpenCV access to the stream URL.',
      }
      setHcResult(stubResult)
      showToast('CCTV headcount triggered. Backend AI processing required.', 'info')
      try {
        const history = await teacherApi.getHeadcountHistory()
        setHcHistory(history)
      } catch {}
    } finally {
      setRunningHc(false)
    }
  }

  const handleSaveHcSettings = async () => {
    if (!hcSettings) return
    setSavingHcSettings(true)
    try {
      await teacherApi.updateHeadcountSettings({
        interval_minutes: hcSettings.interval_minutes,
        is_enabled: hcSettings.is_enabled,
        camera_source: hcSettings.camera_source,
        camera_type: hcSettings.camera_type,
        rtsp_username: hcSettings.rtsp_username,
        rtsp_password: hcSettings.rtsp_password_masked === '********' ? null : hcSettings.rtsp_password_masked,
      })
      showToast('Settings saved!', 'success')
    } catch (err) {
      showToast(err.message || 'Failed to save settings.', 'error')
    } finally {
      setSavingHcSettings(false)
    }
  }

  const hcHistoryColumns = [
    { header: 'Timestamp', key: 'timestamp', render: (r) => fmtDateTime(r.timestamp) },
    { header: 'Detected', key: 'detected_count', render: (r) => <strong>{r.detected_count}</strong> },
    { header: 'RFID Count', key: 'expected_count', render: (r) => r.expected_count },
    { header: 'Result', key: 'status', render: (r) => <StatusBadge status={r.status} /> },
  ]

  // ─── VERIFICATION ────────────────────────────────────────
  const [verificationLogs, setVerificationLogs] = useState([])
  const [verificationLoading, setVerificationLoading] = useState(false)
  const [reviewDialog, setReviewDialog] = useState(null)
  const [reviewStatus, setReviewStatus] = useState('RESOLVED_VALID')
  const [reviewNotes, setReviewNotes] = useState('')
  const [submittingReview, setSubmittingReview] = useState(false)

  useEffect(() => {
    if (activeTab !== 'verification') return
    setVerificationLoading(true)
    teacherApi.getVerificationLogs()
      .then((data) => setVerificationLogs(data))
      .catch((err) => showToast(err.message || 'Failed to load verification logs.', 'error'))
      .finally(() => setVerificationLoading(false))
  }, [activeTab])

  const handleReview = async () => {
    if (!reviewNotes.trim()) { showToast('Add review notes.', 'warning'); return }
    setSubmittingReview(true)
    try {
      await teacherApi.reviewVerification({ log_id: reviewDialog.id, review_status: reviewStatus, reviewer_notes: reviewNotes.trim() })
      showToast('Review submitted.', 'success')
      setReviewDialog(null); setReviewNotes('')
      const data = await teacherApi.getVerificationLogs()
      setVerificationLogs(data)
    } catch (err) {
      showToast(err.message || 'Failed to submit review.', 'error')
    } finally {
      setSubmittingReview(false)
    }
  }

  const verificationColumns = [
    { header: 'Date', key: 'created_at', render: (r) => fmtDate(r.created_at) },
    { header: 'Session', key: 'session_id', render: (r) => `#${r.session_id}` },
    { header: 'RFID', key: 'rfid_count', render: (r) => r.rfid_count ?? '—' },
    { header: 'Camera', key: 'camera_count', render: (r) => r.camera_count ?? '—' },
    { header: 'Gap', key: 'discrepancy_count', render: (r) => r.discrepancy_count ?? '—' },
    { header: 'Status', key: 'review_status', render: (r) => <StatusBadge status={r.review_status} /> },
    {
      header: 'Review', key: 'actions',
      render: (r) => (r.review_status === 'PENDING' || r.review_status === 'PENDING_REVIEW') ? (
        <button className="btn btn-secondary" style={{ fontSize: '0.775rem', padding: '0.3rem 0.75rem' }}
          onClick={() => { setReviewDialog(r); setReviewStatus('RESOLVED_VALID'); setReviewNotes('') }}>
          Review
        </button>
      ) : <span style={{ fontSize: '0.775rem', color: 'var(--text-muted)' }}>Done</span>,
    },
  ]

  // ─── REPORTS (GENERATED SENSOR & MANUAL REPORTS) ────────
  const [generatedReports, setGeneratedReports] = useState([])
  const [loadingGenerated, setLoadingGenerated] = useState(false)
  const [selectedGeneratedId, setSelectedGeneratedId] = useState(null)
  const [activeReportSubTab, setActiveReportSubTab] = useState('all') // 'all' | 'sensor' | 'manual'
  const [reportText, setReportText] = useState('')
  const [reportPreviewTitle, setReportPreviewTitle] = useState('')
  const [loadingReportId, setLoadingReportId] = useState(null)
  const [exportingReportId, setExportingReportId] = useState(null)
  const [copiedReportId, setCopiedReportId] = useState(null)

  const fetchGeneratedReports = useCallback(async () => {
    setLoadingGenerated(true)
    try {
      const data = await teacherApi.getGeneratedReports()
      setGeneratedReports(data?.reports || [])
    } catch (err) {
      showToast(err.message || 'Failed to load generated reports.', 'error')
    } finally {
      setLoadingGenerated(false)
    }
  }, [])

  useEffect(() => {
    if (activeTab !== 'reports') return
    fetchGeneratedReports()
  }, [activeTab, fetchGeneratedReports])

  const handleCopyGeneratedReport = async (report) => {
    const repKey = report.report_key || `${report.report_type}-${report.id}`
    setLoadingReportId(repKey)
    try {
      const res = await teacherApi.copyGeneratedReport(report.id, report.report_type)
      const text = res?.report_text || ''
      setReportText(text)
      setReportPreviewTitle(
        report.report_type === 'sensor'
          ? `Automatic / Sensor Attendance — ${report.section} (Session #${report.session_id})`
          : `Manual Attendance — ${report.section} (#${report.id})`
      )
      try {
        await navigator.clipboard.writeText(text)
        setCopiedReportId(repKey)
        showToast(`${report.report_type === 'sensor' ? 'Sensor' : 'Manual'} report copied to clipboard!`, 'success')
        setTimeout(() => setCopiedReportId(null), 2500)
      } catch {
        showToast('Preview loaded below (clipboard permission blocked).', 'info')
      }
    } catch (err) {
      showToast(err.message || 'Failed to copy report.', 'error')
    } finally {
      setLoadingReportId(null)
    }
  }

  const handleExportGeneratedCSV = async (report) => {
    const repKey = report.report_key || `${report.report_type}-${report.id}`
    setExportingReportId(repKey)
    try {
      const csvText = await teacherApi.exportGeneratedReportCsv(report.id, report.report_type)
      const filename = report.filename || `${report.report_type}_attendance_${report.id}.csv`
      const blob = new Blob([csvText], { type: 'text/csv;charset=utf-8;' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
      showToast(`Downloaded ${filename}`, 'success')
    } catch (err) {
      showToast(err.message || 'Failed to export CSV.', 'error')
    } finally {
      setExportingReportId(null)
    }
  }

  // ─── PROFILE ─────────────────────────────────────────────
  const [teacherProfile, setTeacherProfile] = useState(null)
  const [profileLoading, setProfileLoading] = useState(false)

  useEffect(() => {
    if (activeTab !== 'profile') return
    setProfileLoading(true)
    teacherApi.getProfile()
      .then((data) => setTeacherProfile(data))
      .catch((err) => showToast(err.message || 'Failed to load profile.', 'error'))
      .finally(() => setProfileLoading(false))
  }, [activeTab])

  // ─── SETTINGS ────────────────────────────────────────────
  const [settingsData, setSettingsData] = useState(null)
  const [settingsLoading, setSettingsLoading] = useState(false)
  const [savingSettings, setSavingSettings] = useState(false)

  useEffect(() => {
    if (activeTab !== 'settings') return
    setSettingsLoading(true)
    teacherApi.getHeadcountSettings()
      .then((data) => setSettingsData({ ...data }))
      .catch((err) => showToast(err.message || 'Failed to load settings.', 'error'))
      .finally(() => setSettingsLoading(false))
  }, [activeTab])

  const handleSaveSettings = async () => {
    if (!settingsData) return
    setSavingSettings(true)
    try {
      await teacherApi.updateHeadcountSettings({
        interval_minutes: settingsData.interval_minutes,
        is_enabled: settingsData.is_enabled,
        camera_source: settingsData.camera_source,
        camera_type: settingsData.camera_type,
        rtsp_username: settingsData.rtsp_username,
        rtsp_password: settingsData.rtsp_password_masked === '********' ? null : settingsData.rtsp_password_masked,
      })
      showToast('Settings saved!', 'success')
    } catch (err) {
      showToast(err.message || 'Failed to save.', 'error')
    } finally {
      setSavingSettings(false)
    }
  }

  // ─── Shared: Active Session Banner ───────────────────────
  const SessionBanner = () => {
    if (sessionLoading) return null
    if (!activeSession) {
      return (
        <div style={{ padding: '0.875rem 1.25rem', borderRadius: '0.5rem', background: 'var(--status-absent-bg)', border: '1px solid var(--status-absent)', color: 'var(--status-absent)', fontSize: '0.875rem', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '1.5rem' }}>
          <WifiOff size={16} /> No active session. Go to "Start Attendance" to begin.
        </div>
      )
    }
    return (
      <div style={{ padding: '0.875rem 1.25rem', borderRadius: '0.5rem', background: 'var(--status-present-bg)', border: '1px solid var(--status-present)', color: 'var(--status-present)', fontSize: '0.875rem', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1.5rem', flexWrap: 'wrap' }}>
        <Wifi size={16} />
        <span>🟢 ACTIVE: <strong>{activeSession.subject_name}</strong> — {activeSession.class_name} · Room {activeSession.room_no} · Started {fmtTime(activeSession.start_time)}</span>
        <span style={{ marginLeft: 'auto', fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>Session #{activeSession.id}</span>
      </div>
    )
  }

  // ─── Render ───────────────────────────────────────────────
  return (
    <div style={{ display: 'flex', minHeight: '100vh', background: 'var(--bg-base)' }}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}

      <Sidebar role="teacher" activeTab={activeTab} onSelectTab={(id) => setActiveTab(id)} />

      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0 }}>
        <Header title="Faculty Attendance Dashboard" />

        <main style={{ padding: '2rem', flex: 1, overflowY: 'auto' }}>

          {/* ════ DASHBOARD ════ */}
          {activeTab === 'dashboard' && (
            <div>
              <div className="card" style={{ padding: '1.75rem 2rem', marginBottom: '2rem', display: 'flex', alignItems: 'center', gap: '1.5rem', background: 'linear-gradient(135deg, var(--bg-card) 0%, var(--bg-hover) 100%)' }}>
                <div style={{ width: '4rem', height: '4rem', borderRadius: '50%', background: 'var(--primary-50)', color: 'var(--primary-600)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                  <GraduationCap size={36} />
                </div>
                <div>
                  <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.375rem', fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-present)', background: 'var(--status-present-bg)', padding: '0.2rem 0.6rem', borderRadius: '9999px', marginBottom: '0.5rem' }}>
                    <CheckCircle2 size={12} /> Faculty Authenticated
                  </div>
                  <h2 style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--text-primary)' }}>Welcome, {user?.name || 'Professor'}!</h2>
                  <p style={{ color: 'var(--text-secondary)', fontSize: '0.875rem', marginTop: '0.25rem' }}>
                    Employee ID: <strong>{user?.identifier}</strong> · Department: <strong>{user?.department || 'CSE'}</strong>
                  </p>
                </div>
                <button
                  className="btn btn-secondary"
                  style={{ marginLeft: 'auto', fontSize: '0.825rem' }}
                  onClick={() => {
                    setActiveTab('dashboard')
                    fetchDashboardStats()
                    fetchVerificationData()
                  }}
                  disabled={dashLoading || verifLoading}
                >
                  <RefreshCw
                    size={14}
                    style={dashLoading || verifLoading ? { animation: 'spin 1s linear infinite' } : {}}
                  />
                  <span>Refresh</span>
                </button>
              </div>

              {dashLoading ? <Loading message="Loading dashboard..." /> : (
                <>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1.25rem', marginBottom: '2rem' }}>
                    <StatCard title="Total Sessions" value={dashStats?.totalSessions ?? 0} subtitle="All time" icon={Layers} color="var(--primary-600)" bg="var(--primary-50)" />
                    <StatCard title="Today's Sessions" value={dashStats?.todaySessions ?? 0} subtitle={new Date().toLocaleDateString()} icon={Clock} color="var(--status-late)" bg="var(--status-late-bg)" />
                    <StatCard title="Active Now" value={dashStats?.activeSessions ?? 0} subtitle={dashStats?.activeSessions > 0 ? 'Session running' : 'No active session'} icon={Activity} color={dashStats?.activeSessions > 0 ? 'var(--status-present)' : 'var(--text-muted)'} bg={dashStats?.activeSessions > 0 ? 'var(--status-present-bg)' : 'var(--bg-hover)'} />
                  </div>

                  {dashStats?.session && (
                    <div className="card" style={{ padding: '1.5rem', border: '1.5px solid var(--status-present)', background: 'var(--status-present-bg)', marginBottom: '1.5rem' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: 'var(--status-present)', fontWeight: 700, fontSize: '0.9rem', marginBottom: '0.75rem' }}>
                        <Wifi size={16} /> ACTIVE SESSION RUNNING
                      </div>
                      <div style={{ fontSize: '1.1rem', fontWeight: 700 }}>{dashStats.session.subject_name}</div>
                      <div style={{ color: 'var(--text-secondary)', fontSize: '0.875rem', marginTop: '0.25rem' }}>
                        {dashStats.session.class_name} · Room {dashStats.session.room_no} · Started {fmtTime(dashStats.session.start_time)}
                      </div>
                      <button className="btn btn-primary" style={{ marginTop: '1rem' }} onClick={() => setActiveTab('attendance_table')}>
                        <ChevronRight size={16} /> View Live Attendance
                      </button>
                    </div>
                  )}

                  {/* ════ ATTENDANCE vs. HEADCOUNT VERIFICATION ════ */}
                  {(() => {
                    const scanned = verifData.scanned
                    const headcount = verifData.headcount
                    const diff = headcount - scanned
                    const hasSession = Boolean(verifData.sessionInfo?.id || activeSession?.id)
                    const hasActiveData = verifData.hasData && (scanned > 0 || headcount > 0 || verifData.status === 'STANDALONE_TEST')

                    let borderColor = 'var(--border-default)'
                    let bgColor = 'var(--bg-card)'
                    let accentColor = 'var(--text-secondary)'
                    let badgeBg = 'var(--bg-hover)'
                    let badgeColor = 'var(--text-secondary)'
                    let badgeLabel = 'Awaiting Data'
                    let statusTitle = 'Awaiting Data'
                    let alertIcon = Info
                    let alertMessage = 'Start a session, scan student IDs, and capture a camera headcount to see live verification results.'
                    let showDownloadBtn = false

                    const effectiveStatus = verifData.status && verifData.status !== 'AWAITING_DATA'
                      ? verifData.status
                      : (!hasActiveData ? 'AWAITING_DATA' : (headcount < scanned ? 'PROXY_ALERT' : headcount > scanned ? 'UNSCANNED_STUDENTS' : 'MATCH'))

                    if (!hasActiveData || effectiveStatus === 'AWAITING_DATA') {
                      borderColor = 'var(--border-default)'
                      bgColor = 'var(--bg-card)'
                      accentColor = 'var(--text-secondary)'
                      badgeBg = 'var(--bg-hover)'
                      badgeColor = 'var(--text-secondary)'
                      badgeLabel = 'Awaiting Data'
                      statusTitle = 'Awaiting Data'
                      alertIcon = Info
                      alertMessage = verifData.verdictMessage || 'Start a session, scan student IDs, and capture a camera headcount to see live verification results.'
                    } else if (effectiveStatus === 'STANDALONE_TEST' && !hasSession) {
                      borderColor = 'var(--primary-600)'
                      bgColor = 'var(--primary-50)'
                      accentColor = 'var(--primary-600)'
                      badgeBg = 'var(--primary-600)'
                      badgeColor = '#ffffff'
                      badgeLabel = 'Camera Test Complete'
                      statusTitle = verifData.verdictTitle || 'Camera Test Complete'
                      alertIcon = Camera
                      alertMessage = verifData.verdictMessage || `Detected ${headcount} person(s). Start an attendance session to compare with scanned ID cards.`
                    } else if (effectiveStatus === 'PROXY_ALERT' || headcount < scanned) {
                      borderColor = 'var(--status-absent)'
                      bgColor = 'var(--status-absent-bg)'
                      accentColor = 'var(--status-absent)'
                      badgeBg = 'var(--status-absent)'
                      badgeColor = '#ffffff'
                      badgeLabel = 'Proxy Alert Detected'
                      statusTitle = verifData.verdictTitle || 'Proxy Alert Detected'
                      alertIcon = AlertCircle
                      alertMessage = verifData.verdictMessage || `Warning: Scanned ID cards (${scanned}) exceed the AI headcount (${headcount}) by ${Math.abs(diff)}. Please check for proxy attendance before downloading.`
                    } else if (effectiveStatus === 'UNSCANNED_STUDENTS' || headcount > scanned) {
                      borderColor = '#d97706'
                      bgColor = 'rgba(245, 158, 11, 0.08)'
                      accentColor = '#d97706'
                      badgeBg = '#d97706'
                      badgeColor = '#ffffff'
                      badgeLabel = 'Unscanned Students Detected'
                      statusTitle = verifData.verdictTitle || 'Unscanned Students Detected'
                      alertIcon = AlertCircle
                      alertMessage = verifData.verdictMessage || `Notice: AI headcount (${headcount}) is higher than scanned ID cards (${scanned}) by ${diff}. Some students have not scanned their ID cards yet.`
                    } else {
                      borderColor = 'var(--status-present)'
                      bgColor = 'var(--status-present-bg)'
                      accentColor = 'var(--status-present)'
                      badgeBg = 'var(--status-present)'
                      badgeColor = '#ffffff'
                      badgeLabel = 'No Proxy Detected'
                      statusTitle = 'No Proxy Detected — Attendance is verified and ready to download'
                      alertIcon = CheckCircle2
                      alertMessage = verifData.verdictMessage || `All clear: AI headcount (${headcount}) matches the scanned ID cards (${scanned}) exactly.`
                      showDownloadBtn = Boolean(verifData.sessionInfo?.id || activeSession?.id)
                    }

                    const diffFormatted = diff > 0 ? `+${diff}` : `${diff}`
                    const sessionName = verifData.sessionInfo
                      ? `${verifData.sessionInfo.subject_name || 'Session'} (${verifData.sessionInfo.class_name || 'Class'})`
                      : (activeSession ? `${activeSession.subject_name} (${activeSession.class_name})` : 'Latest Session')

                    return (
                      <div
                        className="card"
                        style={{
                          marginTop: '0.5rem',
                          padding: '1.5rem',
                          border: `2px solid ${borderColor}`,
                          background: bgColor,
                          borderRadius: '0.75rem',
                          boxShadow: '0 4px 14px rgba(0,0,0,0.03)',
                        }}
                      >
                        <style>{`
                          @keyframes spin {
                            from { transform: rotate(0deg); }
                            to { transform: rotate(360deg); }
                          }
                        `}</style>

                        {/* Header bar */}
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            flexWrap: 'wrap',
                            gap: '0.75rem',
                            marginBottom: '1.25rem',
                            paddingBottom: '0.875rem',
                            borderBottom: '1px solid var(--border-default)',
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem' }}>
                            <div
                              style={{
                                width: '38px',
                                height: '38px',
                                borderRadius: '0.5rem',
                                background: 'var(--bg-card)',
                                border: `1.5px solid ${borderColor}`,
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                color: accentColor,
                              }}
                            >
                              <ShieldAlert size={20} />
                            </div>
                            <div>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                                <h3 style={{ fontSize: '1.1rem', fontWeight: 800, margin: 0, color: 'var(--text-primary)' }}>
                                  Attendance vs. Headcount Verification
                                </h3>
                                <span
                                  style={{
                                    fontSize: '0.72rem',
                                    fontWeight: 700,
                                    padding: '0.2rem 0.65rem',
                                    borderRadius: '9999px',
                                    background: badgeBg,
                                    color: badgeColor,
                                    letterSpacing: '0.02em',
                                  }}
                                >
                                  {badgeLabel}
                                </span>
                              </div>
                              <p style={{ margin: '0.2rem 0 0', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                                Session: <strong>{sessionName}</strong> · Real-Time Anti-Proxy AI Verification
                                {verifData.lastVerifiedAt ? ` · Last verified ${fmtDateTime(verifData.lastVerifiedAt)}` : ''}
                              </p>
                            </div>
                          </div>

                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            {verifLoading && (
                              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                                <RefreshCw size={12} style={{ animation: 'spin 1s linear infinite' }} /> Updating live...
                              </span>
                            )}
                            <button
                              className="btn btn-secondary"
                              style={{ fontSize: '0.78rem', padding: '0.35rem 0.75rem' }}
                              onClick={() => fetchVerificationData()}
                              disabled={verifLoading}
                              title="Fetch latest RFID scans and camera headcount"
                            >
                              <RefreshCw size={13} style={verifLoading ? { animation: 'spin 1s linear infinite' } : {}} /> Refresh
                            </button>
                          </div>
                        </div>

                        {/* 3 Live Comparison Metrics */}
                        <div
                          style={{
                            display: 'grid',
                            gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                            gap: '1rem',
                            marginBottom: '1.25rem',
                          }}
                        >
                          {/* 1. Scanned ID Cards */}
                          <div
                            style={{
                              background: 'var(--bg-card)',
                              padding: '1.25rem',
                              borderRadius: '0.625rem',
                              border: '1px solid var(--border-default)',
                              textAlign: 'center',
                              boxShadow: '0 1px 3px rgba(0,0,0,0.02)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.35rem', color: 'var(--primary-600)', marginBottom: '0.35rem' }}>
                              <Scan size={15} />
                              <span style={{ fontSize: '0.72rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                                Scanned ID Cards
                              </span>
                            </div>
                            <div style={{ fontSize: '2.4rem', fontWeight: 900, lineHeight: 1.1, color: 'var(--primary-600)' }}>
                              {scanned}
                            </div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.35rem' }}>
                              Unique student ID cards scanned
                            </div>
                          </div>

                          {/* 2. AI Headcount */}
                          <div
                            style={{
                              background: 'var(--bg-card)',
                              padding: '1.25rem',
                              borderRadius: '0.625rem',
                              border: '1px solid var(--border-default)',
                              textAlign: 'center',
                              boxShadow: '0 1px 3px rgba(0,0,0,0.02)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.35rem', color: accentColor, marginBottom: '0.35rem' }}>
                              <Camera size={15} />
                              <span style={{ fontSize: '0.72rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                                AI Headcount
                              </span>
                            </div>
                            <div style={{ fontSize: '2.4rem', fontWeight: 900, lineHeight: 1.1, color: accentColor }}>
                              {headcount}
                            </div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.35rem' }}>
                              Detected via YOLO26 Vision
                            </div>
                          </div>

                          {/* 3. Proxy Verification Status / Difference */}
                          <div
                            style={{
                              background: 'var(--bg-card)',
                              padding: '1.25rem',
                              borderRadius: '0.625rem',
                              border: '1px solid var(--border-default)',
                              textAlign: 'center',
                              boxShadow: '0 1px 3px rgba(0,0,0,0.02)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.35rem', color: 'var(--text-secondary)', marginBottom: '0.35rem' }}>
                              <Activity size={15} />
                              <span style={{ fontSize: '0.72rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                                Proxy Verification Status
                              </span>
                            </div>
                            <div style={{ fontSize: '1.5rem', fontWeight: 900, lineHeight: 1.3, color: accentColor }}>
                              {badgeLabel}
                            </div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.35rem' }}>
                              Difference: {hasSession ? diffFormatted : '—'} (Headcount − Scanned)
                            </div>
                          </div>
                        </div>

                        {/* Automated Verification Alert Banner */}
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            flexWrap: 'wrap',
                            gap: '0.75rem',
                            padding: '1rem 1.25rem',
                            borderRadius: '0.5rem',
                            background: 'var(--bg-card)',
                            border: `1.5px solid ${borderColor}`,
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem', flex: 1, minWidth: '240px' }}>
                            <div style={{ marginTop: '0.1rem', color: accentColor, flexShrink: 0 }}>
                              {React.createElement(alertIcon, { size: 20 })}
                            </div>
                            <div style={{ flex: 1 }}>
                              <div style={{ fontWeight: 700, fontSize: '0.9rem', color: accentColor, marginBottom: '0.2rem' }}>
                                {statusTitle}
                              </div>
                              <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                                {alertMessage}
                              </div>
                            </div>
                          </div>

                          {showDownloadBtn && (
                            <button
                              className="btn btn-primary"
                              style={{ fontSize: '0.85rem', padding: '0.6rem 1.15rem', background: 'var(--status-present)', borderColor: 'var(--status-present)' }}
                              disabled={downloadingVerifiedCsv}
                              onClick={() => handleDownloadVerifiedReport(verifData.sessionInfo?.id || activeSession?.id)}
                            >
                              <Download size={15} />
                              <span>{downloadingVerifiedCsv ? 'Downloading...' : 'Download Attendance Report'}</span>
                            </button>
                          )}
                        </div>

                        {/* Quick Action Buttons */}
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.625rem', marginTop: '1rem' }}>
                          <button
                            className="btn btn-secondary"
                            style={{ fontSize: '0.8rem', padding: '0.45rem 0.9rem' }}
                            onClick={() => setActiveTab('headcount')}
                          >
                            <Camera size={14} /> Open Camera & Headcount
                          </button>
                          <button
                            className="btn btn-secondary"
                            style={{ fontSize: '0.8rem', padding: '0.45rem 0.9rem' }}
                            onClick={() => setActiveTab('attendance_table')}
                          >
                            <Scan size={14} /> Barcode / RFID Scanner
                          </button>
                          <button
                            className="btn btn-secondary"
                            style={{ fontSize: '0.8rem', padding: '0.45rem 0.9rem' }}
                            onClick={() => setActiveTab('manual_attendance')}
                          >
                            <Edit3 size={14} /> Manual Attendance
                          </button>
                          <button
                            className="btn btn-secondary"
                            style={{ fontSize: '0.8rem', padding: '0.45rem 0.9rem' }}
                            onClick={() => setActiveTab('verification')}
                          >
                            <ShieldAlert size={14} /> Headcount History & Logs
                          </button>
                        </div>
                      </div>
                    )
                  })()}
                </>
              )}
            </div>
          )}

          {/* ════ START SESSION ════ */}
          {activeTab === 'start_session' && (
            <div style={{ maxWidth: '640px' }}>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, marginBottom: '1.5rem' }}>Start Attendance Session</h2>

              {activeSession ? (
                <div className="card" style={{ padding: '1.5rem', marginBottom: '1.5rem', border: '1.5px solid var(--status-present)', background: 'var(--status-present-bg)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: 'var(--status-present)', fontWeight: 700, marginBottom: '0.75rem' }}>
                    <Wifi size={16} /> Active Session Running
                  </div>
                  <div style={{ fontWeight: 700, fontSize: '1rem' }}>{activeSession.subject_name}</div>
                  <div style={{ color: 'var(--text-secondary)', fontSize: '0.875rem' }}>{activeSession.class_name} · {activeSession.room_no} · Started {fmtTime(activeSession.start_time)}</div>
                  <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1.25rem', flexWrap: 'wrap' }}>
                    <button className="btn btn-primary" disabled={completingSensor} onClick={handleCompleteSensorAttendance}>
                      <CheckCircle2 size={15} /> {completingSensor ? 'Completing...' : 'Complete Attendance'}
                    </button>
                    <button className="btn btn-secondary" onClick={() => setActiveTab('attendance_table')}><Users size={15} /> View Attendance</button>
                    <button className="btn btn-secondary" onClick={() => setActiveTab('manual_attendance')}><Edit3 size={15} /> Manual Attendance</button>
                    <button className="btn" style={{ background: 'var(--status-absent)', color: '#fff' }} disabled={endingSession || completingSensor} onClick={handleEndSession}>
                      <XCircle size={15} /> {endingSession ? 'Ending...' : 'End Without Report'}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="card" style={{ padding: '1.75rem' }}>
                  <p style={{ fontSize: '0.875rem', color: 'var(--text-secondary)', marginBottom: '1.5rem' }}>
                    Select a class and subject to start recording real-time student attendance.
                  </p>
                  <div className="form-group">
                    <label className="form-label">Class *</label>
                    <select
                      className="form-input"
                      value={sessionForm.class_id}
                      onChange={(e) => setSessionForm((f) => ({ ...f, class_id: e.target.value }))}
                    >
                      <option value="">Select Class</option>
                      {classes.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Subject *</label>
                    <select
                      className="form-input"
                      value={sessionForm.subject_id}
                      onChange={(e) => setSessionForm((f) => ({ ...f, subject_id: e.target.value }))}
                    >
                      <option value="">Select Subject</option>
                      {subjects.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.code === s.name ? s.name : `${s.code} - ${s.name}`}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Room / Lab (Optional)</label>
                    <input
                      className="form-input"
                      type="text"
                      placeholder="e.g. Room 301, Lab-IoT-1"
                      value={sessionForm.room_no}
                      onChange={(e) => setSessionForm((f) => ({ ...f, room_no: e.target.value }))}
                    />
                  </div>
                  <button
                    className="btn btn-primary"
                    style={{
                      width: '100%',
                      padding: '0.875rem',
                      fontSize: '1rem',
                      fontWeight: 600,
                      opacity: (!sessionForm.class_id || !sessionForm.subject_id || startingSession) ? 0.6 : 1,
                      cursor: (!sessionForm.class_id || !sessionForm.subject_id || startingSession) ? 'not-allowed' : 'pointer',
                    }}
                    disabled={startingSession || !sessionForm.class_id || !sessionForm.subject_id}
                    onClick={handleStartSession}
                  >
                    <PlayCircle size={18} /> {startingSession ? 'Starting Session...' : 'Start Attendance Session'}
                  </button>
                </div>
              )}
            </div>
          )}

          {/* ════ ATTENDANCE TABLE ════ */}
          {activeTab === 'attendance_table' && (() => {
            const effectiveFilter = (!activeSession && attendanceSessionFilter === 'active') ? 'all' : attendanceSessionFilter
            const baseRecords = effectiveFilter === 'active'
              ? attendanceRecords
              : effectiveFilter === 'all'
                ? (allAttendanceRecords.length > 0 ? allAttendanceRecords : attendanceRecords)
                : allAttendanceRecords.filter((r) => String(r.session_id) === String(effectiveFilter))

            const q = attendanceSearch.trim().toLowerCase()
            const filteredRecords = q
              ? baseRecords.filter((r) => {
                  const hay = [
                    r.name,
                    r.roll_no,
                    r.usn,
                    r.card_id,
                    r.rfid_uid,
                    r.subject_name,
                    r.subject_code,
                    r.class_name,
                    r.session_id ? `#${r.session_id}` : '',
                  ]
                    .filter(Boolean)
                    .join(' ')
                    .toLowerCase()
                  return hay.includes(q)
                })
              : baseRecords

            const emptyMsg = !activeSession && baseRecords.length === 0
              ? 'No attendance session is active and zero scans have been recorded yet. Start a session in "Start Attendance" to collect live RFID scans.'
              : activeSession && baseRecords.length === 0
                ? 'Active session running — waiting for student RFID card scans (auto-refreshing every 4s)...'
                : 'No student attendance records match the selected search or session filter.'

            return (
              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                    <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0 }}>Live Attendance Table</h2>
                    {activeSession && (
                      <span style={{ fontSize: '0.75rem', fontWeight: 700, padding: '0.2rem 0.65rem', borderRadius: '9999px', background: 'var(--status-present-bg)', color: 'var(--status-present)' }}>
                        ● Live 4s Auto-Refresh
                      </span>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', flexWrap: 'wrap' }}>
                    <button className="btn btn-secondary" style={{ fontSize: '0.825rem' }} onClick={() => fetchAttendance(false)} disabled={attendanceLoading}>
                      <RefreshCw size={14} style={attendanceLoading ? { animation: 'spin 1s linear infinite' } : {}} /> Refresh
                    </button>
                    {activeSession && (
                      <button
                        className="btn btn-primary"
                        style={{ fontSize: '0.825rem', background: 'var(--status-present)', borderColor: 'var(--status-present)' }}
                        onClick={handleCompleteSensorAttendance}
                        disabled={completingSensor}
                      >
                        <CheckCircle2 size={15} /> {completingSensor ? 'Completing...' : 'Complete Attendance'}
                      </button>
                    )}
                  </div>
                </div>

                <SessionBanner />

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '1rem', marginBottom: '1.5rem' }}>
                  <StatCard title="Total Records" value={filteredRecords.length} icon={Users} color="var(--primary-600)" bg="var(--primary-50)" />
                  <StatCard title="Present" value={filteredRecords.filter((r) => r.status === 'PRESENT').length} icon={CheckCircle2} color="var(--status-present)" bg="var(--status-present-bg)" />
                  <StatCard title="Absent" value={filteredRecords.filter((r) => r.status === 'ABSENT').length} icon={XCircle} color="var(--status-absent)" bg="var(--status-absent-bg)" />
                </div>

                {activeSession && (
                  <div className="card" style={{ padding: '1.25rem', marginBottom: '1.5rem', display: 'flex', gap: '0.75rem', alignItems: 'flex-end', flexWrap: 'wrap' }}>
                    <div style={{ flex: 1, minWidth: '220px' }}>
                      <label className="form-label" style={{ fontSize: '0.8rem' }}>Simulate RFID / STM32 Scan</label>
                      <input className="form-input" type="text" placeholder="Roll No or Card UID (e.g. 21cs001)" value={scanInput} onChange={(e) => setScanInput(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && handleSimulateScan()} style={{ fontFamily: 'var(--font-mono)' }} />
                    </div>
                    <button className="btn btn-primary" disabled={scanning} onClick={handleSimulateScan} style={{ padding: '0.65rem 1.25rem' }}>
                      <Scan size={16} /> {scanning ? 'Scanning...' : 'Scan'}
                    </button>
                  </div>
                )}

                {/* Search & Session Filter Bar */}
                <div className="card" style={{ padding: '1rem 1.25rem', marginBottom: '1.25rem', display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center' }}>
                  <div style={{ flex: 2, minWidth: '220px', position: 'relative' }}>
                    <Search size={15} style={{ position: 'absolute', left: '0.75rem', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }} />
                    <input
                      className="form-input"
                      type="text"
                      value={attendanceSearch}
                      onChange={(e) => setAttendanceSearch(e.target.value)}
                      placeholder="Search by Student Name, Roll/USN, RFID UID, or Subject..."
                      style={{ paddingLeft: '2.25rem' }}
                    />
                  </div>
                  <div style={{ flex: 1, minWidth: '220px' }}>
                    <select
                      className="form-input"
                      value={effectiveFilter}
                      onChange={(e) => setAttendanceSessionFilter(e.target.value)}
                    >
                      {activeSession && (
                        <option value="active">Active Session (#{activeSession.id} — {activeSession.subject_name})</option>
                      )}
                      <option value="all">All Sessions (Live + History)</option>
                      {attendanceSessionOptions.map((s) => (
                        <option key={s.id} value={String(s.id)}>
                          #{s.id} · {s.class_name} · {s.subject_name} ({s.status})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {attendanceLoading && filteredRecords.length === 0 ? (
                  <Loading message="Loading attendance records..." />
                ) : (
                  <DataTable
                    columns={attendanceColumns}
                    data={filteredRecords}
                    highlightRowId={newRowId}
                    emptyMessage={emptyMsg}
                    rowKey="record_id"
                  />
                )}
              </div>
            )
          })()}

          {/* ════ MANUAL ATTENDANCE ════ */}
          {activeTab === 'manual_attendance' && (() => {
            const totalStudents = manualRoster.length
            const presentStudents = manualRoster.filter((s) => s.status === 'PRESENT').length
            const absentStudents = manualRoster.filter((s) => s.status === 'ABSENT').length
            const query = manualSearch.trim().toLowerCase()
            const filteredRoster = query
              ? manualRoster.filter(
                  (s) =>
                    s.name.toLowerCase().includes(query) ||
                    s.usn.toLowerCase().includes(query)
                )
              : manualRoster

            return (
              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div>
                    <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0 }}>Manual Attendance</h2>
                    <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', marginTop: '0.25rem' }}>
                      Select a section (A–L) to mark and complete manual attendance
                    </p>
                  </div>
                  <button
                    className="btn btn-secondary"
                    style={{ fontSize: '0.825rem' }}
                    onClick={handleResetManualRoster}
                    disabled={savingManual}
                  >
                    <RefreshCw size={14} /> Reset Section
                  </button>
                </div>

                {/* Section & Date Selector Card */}
                <div
                  className="card"
                  style={{
                    padding: '1.125rem 1.25rem',
                    marginBottom: '1.25rem',
                    display: 'flex',
                    alignItems: 'flex-end',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '1rem',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'flex-end', gap: '1rem', flexWrap: 'wrap', flex: '1 1 360px' }}>
                    <div style={{ minWidth: '190px', flex: '0 1 220px' }}>
                      <label htmlFor="manual-section-select" className="form-label" style={{ display: 'block', marginBottom: '0.35rem' }}>
                        Section
                      </label>
                      <select
                        id="manual-section-select"
                        className="form-input"
                        value={manualSection}
                        onChange={(e) => handleSectionChange(e.target.value)}
                      >
                        {SECTION_OPTIONS.map((sec) => (
                          <option key={sec} value={sec}>
                            Section {sec}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div style={{ minWidth: '180px', flex: '0 1 200px' }}>
                      <label htmlFor="manual-attendance-date" className="form-label" style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', marginBottom: '0.35rem' }}>
                        <Calendar size={13} /> Date
                      </label>
                      <input
                        id="manual-attendance-date"
                        className="form-input"
                        type="date"
                        value={manualDate}
                        onChange={(e) => {
                          setManualDate(e.target.value)
                          setManualDirty(true)
                        }}
                      />
                    </div>

                    <div style={{ minWidth: '220px', flex: '1 1 240px' }}>
                      <label htmlFor="manual-subject-select" className="form-label" style={{ display: 'block', marginBottom: '0.35rem' }}>
                        Subject (Optional)
                      </label>
                      <select
                        id="manual-subject-select"
                        className="form-input"
                        value={manualSubjectId}
                        onChange={(e) => setManualSubjectId(e.target.value)}
                      >
                        <option value="">General / No Specific Subject</option>
                        {subjects.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.code === s.name ? s.name : `${s.code} - ${s.name}`}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>

                {totalStudents === 0 ? (
                  <div className="card" style={{ padding: '2rem', textAlign: 'center' }}>
                    <EmptyState
                      icon={Users}
                      title={`No Students Found for Section ${manualSection}`}
                      description={`No student records are listed under Section "${manualSection}" in studentsData.json.`}
                    />
                  </div>
                ) : (
                  <>
                    {/* Live Summary Counters */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: '1rem', marginBottom: '1.25rem' }}>
                      <StatCard
                        title="Total"
                        value={totalStudents}
                        subtitle={`Section ${manualSection}`}
                        icon={Users}
                        color="var(--primary-600)"
                        bg="var(--primary-50)"
                      />
                      <StatCard
                        title="Present"
                        value={presentStudents}
                        subtitle={`${totalStudents > 0 ? Math.round((presentStudents / totalStudents) * 100) : 0}% attendance`}
                        icon={CheckCircle2}
                        color="var(--status-present)"
                        bg="var(--status-present-bg)"
                      />
                      <StatCard
                        title="Absent"
                        value={absentStudents}
                        subtitle="Marked absent"
                        icon={XCircle}
                        color="var(--status-absent)"
                        bg="var(--status-absent-bg)"
                      />
                    </div>

                    {/* Search & Quick Actions Toolbar */}
                    <div
                      className="card"
                      style={{
                        padding: '1rem 1.25rem',
                        marginBottom: '1.25rem',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        flexWrap: 'wrap',
                        gap: '0.875rem',
                      }}
                    >
                      <div style={{ position: 'relative', flex: '1 1 260px', maxWidth: '380px' }}>
                        <Search
                          size={16}
                          style={{
                            position: 'absolute',
                            left: '0.75rem',
                            top: '50%',
                            transform: 'translateY(-50%)',
                            color: 'var(--text-muted)',
                            pointerEvents: 'none',
                          }}
                        />
                        <input
                          className="form-input"
                          type="text"
                          placeholder="Search by Student Name or USN..."
                          value={manualSearch}
                          onChange={(e) => setManualSearch(e.target.value)}
                          style={{ paddingLeft: '2.25rem', width: '100%' }}
                        />
                      </div>

                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', flexWrap: 'wrap' }}>
                        {manualDirty && (
                          <span
                            style={{
                              fontSize: '0.75rem',
                              fontWeight: 700,
                              color: '#d97706',
                              background: 'rgba(245, 158, 11, 0.12)',
                              padding: '0.3rem 0.65rem',
                              borderRadius: '9999px',
                            }}
                          >
                            Unsaved changes
                          </span>
                        )}
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={handleMarkAllPresent}
                          disabled={savingManual}
                        >
                          <CheckSquare size={15} /> Mark All Present
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={handleMarkAllAbsent}
                          disabled={savingManual}
                        >
                          <XCircle size={15} /> Mark All Absent
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={handleCompleteManualAttendance}
                          disabled={savingManual}
                        >
                          <CheckCircle2 size={15} /> {savingManual ? 'Completing...' : 'Complete Attendance'}
                        </button>
                      </div>
                    </div>

                    {/* Roster Table */}
                    <div className="card" style={{ overflowX: 'auto' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
                        <thead>
                          <tr style={{ borderBottom: '1.5px solid var(--border-default)', background: 'var(--bg-hover)' }}>
                            <th style={{ padding: '0.85rem 1rem', fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', width: '80px' }}>Sl. No</th>
                            <th style={{ padding: '0.85rem 1rem', fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', width: '130px' }}>Test Roll No</th>
                            <th style={{ padding: '0.85rem 1rem', fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', width: '140px' }}>USN</th>
                            <th style={{ padding: '0.85rem 1rem', fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase' }}>Student Name</th>
                            <th style={{ padding: '0.85rem 1rem', fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', width: '130px' }}>Status</th>
                            <th style={{ padding: '0.85rem 1rem', fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', width: '190px' }}>Attendance</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredRoster.length === 0 ? (
                            <tr>
                              <td colSpan={6} style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.9rem' }}>
                                No students in Section {manualSection} match "{manualSearch}".
                              </td>
                            </tr>
                          ) : (
                            filteredRoster.map((student) => {
                              const isPresent = student.status === 'PRESENT'
                              return (
                                <tr
                                  key={student.usn}
                                  style={{
                                    borderBottom: '1px solid var(--border-default)',
                                    background: isPresent ? 'rgba(34, 197, 94, 0.03)' : 'rgba(239, 68, 68, 0.03)',
                                  }}
                                >
                                  <td style={{ padding: '0.75rem 1rem', fontWeight: 700, color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)', fontSize: '0.85rem' }}>
                                    {student.slNo}
                                  </td>
                                  <td style={{ padding: '0.75rem 1rem', fontWeight: 600, color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)', fontSize: '0.85rem' }}>
                                    {student.rollNo}
                                  </td>
                                  <td style={{ padding: '0.75rem 1rem', fontWeight: 600, color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)', fontSize: '0.85rem' }}>
                                    {student.usn}
                                  </td>
                                  <td style={{ padding: '0.75rem 1rem', fontWeight: 600, color: 'var(--text-primary)', fontSize: '0.9rem' }}>
                                    {student.name}
                                  </td>
                                  <td style={{ padding: '0.75rem 1rem' }}>
                                    <StatusBadge status={student.status} />
                                  </td>
                                  <td style={{ padding: '0.75rem 1rem' }}>
                                    <div style={{ display: 'inline-flex', borderRadius: '0.375rem', overflow: 'hidden', border: '1px solid var(--border-default)' }}>
                                      <button
                                        type="button"
                                        onClick={() => handleToggleStudentStatus(student.usn, 'PRESENT')}
                                        style={{
                                          padding: '0.35rem 0.7rem',
                                          fontSize: '0.775rem',
                                          fontWeight: 700,
                                          border: 'none',
                                          cursor: 'pointer',
                                          background: isPresent ? 'var(--status-present)' : 'var(--bg-card)',
                                          color: isPresent ? '#ffffff' : 'var(--text-secondary)',
                                        }}
                                      >
                                        Present
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => handleToggleStudentStatus(student.usn, 'ABSENT')}
                                        style={{
                                          padding: '0.35rem 0.7rem',
                                          fontSize: '0.775rem',
                                          fontWeight: 700,
                                          border: 'none',
                                          borderLeft: '1px solid var(--border-default)',
                                          cursor: 'pointer',
                                          background: !isPresent ? 'var(--status-absent)' : 'var(--bg-card)',
                                          color: !isPresent ? '#ffffff' : 'var(--text-secondary)',
                                        }}
                                      >
                                        Absent
                                      </button>
                                    </div>
                                  </td>
                                </tr>
                              )
                            })
                          )}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </div>
            )
          })()}

          {/* ════ HEADCOUNT & CAMERA ════ */}
          {activeTab === 'headcount' && (
            <div>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1.25rem' }}>
                <div>
                  <h2 style={{ fontSize: '1.35rem', fontWeight: 800 }}>Classroom Camera & Headcount</h2>
                  <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', marginTop: '0.2rem' }}>
                    Live AI vision & student proxy verification feed
                  </p>
                </div>
                <div style={{ display: 'flex', gap: '0.5rem', background: 'var(--bg-hover)', padding: '0.25rem', borderRadius: '0.5rem', border: '1px solid var(--border-default)' }}>
                  <button
                    className={`btn ${cameraMode === 'WEBCAM' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ fontSize: '0.775rem', padding: '0.35rem 0.75rem', borderRadius: '0.375rem' }}
                    onClick={() => handleSetCameraMode('WEBCAM')}
                  >
                    <Video size={14} /> Laptop Camera
                  </button>
                  <button
                    className={`btn ${cameraMode === 'CCTV' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ fontSize: '0.775rem', padding: '0.35rem 0.75rem', borderRadius: '0.375rem' }}
                    onClick={() => handleSetCameraMode('CCTV')}
                  >
                    <Camera size={14} /> CCTV / IP Feed
                  </button>
                </div>
              </div>

              <SessionBanner />

              {/* ─── CAMERA VIEWPORT CARD ─── */}
              <div className="card" style={{ padding: '1.5rem', marginBottom: '1.5rem', overflow: 'hidden' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                    <div style={{ width: '0.625rem', height: '0.625rem', borderRadius: '50%', background: isCameraActive ? '#22c55e' : '#94a3b8', boxShadow: isCameraActive ? '0 0 8px #22c55e' : 'none' }} />
                    <span style={{ fontWeight: 700, fontSize: '0.95rem' }}>
                      {cameraMode === 'WEBCAM' ? 'Laptop Webcam Feed' : `CCTV / IP Feed${isCctvConnected ? ` — ${cctvConfig.ip}` : ''}`}
                    </span>
                    <span style={{ fontSize: '0.75rem', padding: '0.15rem 0.5rem', borderRadius: '9999px', background: isCameraActive ? 'var(--status-present-bg)' : 'var(--bg-hover)', color: isCameraActive ? 'var(--status-present)' : 'var(--text-muted)', fontWeight: 600 }}>
                      {isCameraActive ? '● LIVE STREAMING' : 'IDLE / OFF'}
                    </span>
                  </div>

                  {cameraMode === 'WEBCAM' && (
                    <div style={{ display: 'flex', gap: '0.5rem' }}>
                      {!isCameraActive ? (
                        <button
                          className="btn btn-primary"
                          style={{ fontSize: '0.825rem', padding: '0.45rem 1rem' }}
                          onClick={startCamera}
                        >
                          <Video size={15} /> Open Laptop Camera
                        </button>
                      ) : (
                        <button
                          className="btn"
                          style={{ fontSize: '0.825rem', padding: '0.45rem 1rem', background: 'var(--status-absent)', color: '#fff' }}
                          onClick={stopCamera}
                        >
                          <VideoOff size={15} /> Stop Camera
                        </button>
                      )}
                    </div>
                  )}
                </div>

                {/* Error Banner */}
                {cameraError && (
                  <div style={{ padding: '0.875rem 1rem', borderRadius: '0.5rem', background: 'var(--status-absent-bg)', border: '1px solid var(--status-absent)', color: 'var(--status-absent)', fontSize: '0.825rem', marginBottom: '1rem', display: 'flex', alignItems: 'flex-start', gap: '0.625rem' }}>
                    <AlertCircle size={18} style={{ flexShrink: 0, marginTop: '0.1rem' }} />
                    <div>
                      <strong>Camera Notice:</strong> {cameraError}
                    </div>
                  </div>
                )}

                {/* Video Viewport Area */}
                {cameraMode === 'WEBCAM' ? (
                  <div style={{ position: 'relative', width: '100%', minHeight: '380px', maxHeight: '520px', borderRadius: '0.75rem', background: '#0f172a', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden', border: '2px solid var(--border-default)' }}>
                    {/* Live Video Element */}
                    <video
                      ref={videoRef}
                      autoPlay
                      playsInline
                      muted
                      style={{
                        width: '100%',
                        height: '100%',
                        maxHeight: '520px',
                        objectFit: 'cover',
                        display: isCameraActive ? 'block' : 'none',
                        transform: 'scaleX(-1)', // Mirror webcam for intuitive user experience
                      }}
                    />

                    {/* Camera Off Placeholder */}
                    {!isCameraActive && (
                      <div style={{ textAlign: 'center', padding: '3rem 1.5rem', color: '#94a3b8' }}>
                        <div style={{ width: '4.5rem', height: '4.5rem', borderRadius: '50%', background: 'rgba(59, 130, 246, 0.1)', color: 'var(--primary-600)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', marginBottom: '1rem' }}>
                          <Camera size={36} />
                        </div>
                        <h4 style={{ color: '#f8fafc', fontSize: '1.1rem', fontWeight: 700, marginBottom: '0.35rem' }}>
                          Laptop Camera is Closed
                        </h4>
                        <p style={{ fontSize: '0.85rem', maxWidth: '420px', margin: '0 auto 1.5rem', color: '#94a3b8', lineHeight: 1.5 }}>
                          Click the button below to turn on your laptop's built-in webcam. The live video will display here for real-time headcount verification.
                        </p>
                        <button
                          className="btn btn-primary"
                          style={{ padding: '0.75rem 1.75rem', fontSize: '0.95rem', fontWeight: 600, boxShadow: '0 4px 14px rgba(37, 99, 235, 0.4)' }}
                          onClick={startCamera}
                        >
                          <Video size={18} /> Open Laptop Camera
                        </button>
                      </div>
                    )}

                    {/* Active Overlay Header & Grid */}
                    {isCameraActive && (
                      <>
                        <div style={{ position: 'absolute', top: '1rem', left: '1rem', right: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', pointerEvents: 'none' }}>
                          <div style={{ background: 'rgba(0,0,0,0.65)', backdropFilter: 'blur(4px)', color: '#22c55e', padding: '0.3rem 0.75rem', borderRadius: '9999px', fontSize: '0.75rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '0.4rem', border: '1px solid rgba(34, 197, 94, 0.3)' }}>
                            <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#22c55e' }} />
                            REC · LIVE WEBCAM
                          </div>
                          {activeSession && (
                            <div style={{ background: 'rgba(0,0,0,0.65)', backdropFilter: 'blur(4px)', color: '#f8fafc', padding: '0.3rem 0.75rem', borderRadius: '9999px', fontSize: '0.75rem', fontWeight: 600 }}>
                              {activeSession.subject_name} · Room {activeSession.room_no}
                            </div>
                          )}
                        </div>

                        {/* Subtle viewfinder crosshairs */}
                        <div style={{ position: 'absolute', top: '50%', left: '50%', width: '120px', height: '120px', transform: 'translate(-50%, -50%)', border: '1px dashed rgba(255,255,255,0.25)', borderRadius: '0.5rem', pointerEvents: 'none' }} />
                      </>
                    )}
                  </div>
                ) : (
                  /* ═══════════════════════════════════════════════
                     CCTV / IP FEED TAB — Configuration + Viewer
                  ═══════════════════════════════════════════════ */
                  <div>
                    {/* ── CCTV Camera Configuration Form ── */}
                    <div className="card" style={{ padding: '1.5rem', marginBottom: '1.25rem', border: '1px solid var(--border-default)' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', marginBottom: '1.25rem' }}>
                        <div style={{ width: '2rem', height: '2rem', borderRadius: '0.375rem', background: 'var(--primary-50)', color: 'var(--primary-600)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                          <Globe size={16} />
                        </div>
                        <div>
                          <h3 style={{ fontWeight: 700, fontSize: '0.95rem', margin: 0 }}>CCTV Camera Configuration</h3>
                          <p style={{ fontSize: '0.775rem', color: 'var(--text-muted)', margin: 0 }}>Enter your IP camera details to generate and connect to the live stream</p>
                        </div>
                      </div>

                      {/* ── RTSP Helper Note ── */}
                      {cctvConfig.protocol === 'rtsp' && (
                        <div style={{ display: 'flex', gap: '0.5rem', padding: '0.75rem 1rem', borderRadius: '0.5rem', background: 'rgba(234, 179, 8, 0.08)', border: '1px solid rgba(234, 179, 8, 0.3)', marginBottom: '1.25rem', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                          <Info size={15} style={{ color: '#d97706', flexShrink: 0, marginTop: '0.1rem' }} />
                          <span>
                            <strong style={{ color: '#d97706' }}>RTSP Protocol Note:</strong> Browsers cannot play raw RTSP streams directly.
                            You need a local gateway (e.g., <strong>MediaMTX</strong> or <strong>go2rtc</strong>) that converts RTSP → HLS or WebRTC.
                            Alternatively, switch to <strong>HTTP / MJPEG</strong> or <strong>HLS (.m3u8)</strong> if your camera supports them — those play directly in the browser.
                          </span>
                        </div>
                      )}

                      {/* ── Form Grid ── */}
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
                        {/* IP Address */}
                        <div className="form-group" style={{ margin: 0 }}>
                          <label className="form-label">IP Address *</label>
                          <input
                            className="form-input"
                            type="text"
                            placeholder="e.g., 192.168.1.64"
                            value={cctvConfig.ip}
                            onChange={(e) => setCctvConfig((c) => ({ ...c, ip: e.target.value }))}
                            disabled={isCctvConnected}
                          />
                        </div>

                        {/* Port */}
                        <div className="form-group" style={{ margin: 0 }}>
                          <label className="form-label">Port Number *</label>
                          <input
                            className="form-input"
                            type="number"
                            min={1}
                            max={65535}
                            placeholder="e.g., 554 or 8080"
                            value={cctvConfig.port}
                            onChange={(e) => setCctvConfig((c) => ({ ...c, port: e.target.value }))}
                            disabled={isCctvConnected}
                          />
                        </div>

                        {/* Protocol */}
                        <div className="form-group" style={{ margin: 0 }}>
                          <label className="form-label">Protocol</label>
                          <select
                            className="form-input"
                            value={cctvConfig.protocol}
                            onChange={(e) => setCctvConfig((c) => ({ ...c, protocol: e.target.value }))}
                            disabled={isCctvConnected}
                          >
                            <option value="rtsp">RTSP (rtsp://)</option>
                            <option value="http">HTTP / MJPEG (http://)</option>
                            <option value="https">HTTPS / MJPEG (https://)</option>
                            <option value="hls">HLS (.m3u8 via http)</option>
                          </select>
                        </div>

                        {/* Channel / Stream Path */}
                        <div className="form-group" style={{ margin: 0 }}>
                          <label className="form-label">Channel / Stream Path *</label>
                          <input
                            className="form-input"
                            type="text"
                            placeholder="e.g., /Streaming/Channels/101"
                            value={cctvConfig.path}
                            onChange={(e) => setCctvConfig((c) => ({ ...c, path: e.target.value }))}
                            disabled={isCctvConnected}
                            style={{ fontFamily: 'var(--font-mono)', fontSize: '0.825rem' }}
                          />
                        </div>

                        {/* Username */}
                        <div className="form-group" style={{ margin: 0 }}>
                          <label className="form-label">Username <span style={{ fontWeight: 400, color: 'var(--text-muted)' }}>(optional)</span></label>
                          <input
                            className="form-input"
                            type="text"
                            placeholder="e.g., admin"
                            value={cctvConfig.username}
                            onChange={(e) => setCctvConfig((c) => ({ ...c, username: e.target.value }))}
                            disabled={isCctvConnected}
                            autoComplete="off"
                          />
                        </div>

                        {/* Password */}
                        <div className="form-group" style={{ margin: 0 }}>
                          <label className="form-label" style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>Password <span style={{ fontWeight: 400, color: 'var(--text-muted)' }}>(optional)</span></span>
                            <button
                              type="button"
                              onClick={() => setShowCctvPassword(!showCctvPassword)}
                              style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '0.2rem', fontSize: '0.75rem', padding: 0 }}
                            >
                              {showCctvPassword ? <EyeOff size={12} /> : <Eye size={12} />}
                              {showCctvPassword ? 'Hide' : 'Show'}
                            </button>
                          </label>
                          <input
                            className="form-input"
                            type={showCctvPassword ? 'text' : 'password'}
                            placeholder="Camera password"
                            value={cctvConfig.password}
                            onChange={(e) => setCctvConfig((c) => ({ ...c, password: e.target.value }))}
                            disabled={isCctvConnected}
                            autoComplete="new-password"
                          />
                        </div>
                      </div>

                      {/* ── Auto-Generated URL Preview ── */}
                      {cctvPreviewUrl && (
                        <div style={{ padding: '0.625rem 0.875rem', background: 'var(--bg-hover)', borderRadius: '0.5rem', border: '1px solid var(--border-default)', marginBottom: '1rem' }}>
                          <div style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: '0.3rem' }}>
                            Auto-Generated Stream URL Preview
                          </div>
                          <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.8rem', color: 'var(--primary-600)', wordBreak: 'break-all', lineHeight: 1.5 }}>
                            {cctvPreviewUrl}
                          </div>
                          <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', marginTop: '0.25rem' }}>
                            🔒 Password shown as ●●●●●● in preview for security
                          </div>
                        </div>
                      )}

                      {/* ── Validation Error ── */}
                      {cctvConfigError && (
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.625rem 0.875rem', background: 'var(--status-absent-bg)', border: '1px solid var(--status-absent)', borderRadius: '0.5rem', color: 'var(--status-absent)', fontSize: '0.825rem', marginBottom: '1rem' }}>
                          <AlertCircle size={15} style={{ flexShrink: 0 }} />
                          {cctvConfigError}
                        </div>
                      )}

                      {/* ── Action Buttons ── */}
                      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
                        {!isCctvConnected ? (
                          <button className="btn btn-primary" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.65rem 1.5rem' }} onClick={handleConnectCctv}>
                            <Link size={16} /> Connect CCTV
                          </button>
                        ) : (
                          <button className="btn" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.65rem 1.5rem', background: 'var(--status-absent)', color: '#fff' }} onClick={handleDisconnectCctv}>
                            <Unlink size={16} /> Disconnect
                          </button>
                        )}
                        {!isCctvConnected && (
                          <button
                            className="btn btn-secondary"
                            style={{ fontSize: '0.825rem' }}
                            onClick={() => {
                              setCctvConfig({ ip: '', port: '554', username: '', password: '', path: '/Streaming/Channels/101', protocol: 'rtsp' })
                              setCctvConfigError('')
                            }}
                          >
                            Reset
                          </button>
                        )}
                      </div>
                    </div>

                    {/* ── CCTV Stream Viewer ── */}
                    <div style={{ width: '100%', minHeight: '360px', borderRadius: '0.75rem', background: '#0f172a', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden', border: `2px solid ${isCctvConnected ? 'var(--status-present)' : 'var(--border-default)'}`, position: 'relative' }}>
                      {isCctvConnected && cctvStreamUrl ? (
                        cctvConfig.protocol === 'rtsp' ? (
                          /* RTSP cannot play in browser directly — show gateway prompt */
                          <div style={{ textAlign: 'center', padding: '2rem', color: '#94a3b8' }}>
                            <Info size={40} style={{ color: '#d97706', margin: '0 auto 0.75rem', display: 'block' }} />
                            <div style={{ fontWeight: 700, color: '#f8fafc', marginBottom: '0.5rem', fontSize: '1rem' }}>RTSP Stream — Gateway Required</div>
                            <div style={{ fontSize: '0.8rem', maxWidth: '480px', lineHeight: 1.6, color: '#94a3b8', margin: '0 auto 1rem' }}>
                              Browsers cannot display raw RTSP streams. Configure a local <strong style={{ color: '#fbbf24' }}>MediaMTX</strong> or <strong style={{ color: '#fbbf24' }}>go2rtc</strong> gateway
                              to relay this feed as HLS or WebRTC, then switch the Protocol to <strong>HLS (.m3u8)</strong> or <strong>HTTP/MJPEG</strong>.
                            </div>
                            <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.775rem', background: 'rgba(0,0,0,0.5)', padding: '0.5rem 1rem', borderRadius: '0.375rem', color: '#67e8f9', display: 'inline-block', maxWidth: '100%', wordBreak: 'break-all' }}>
                              {cctvActualUrl}
                            </div>
                          </div>
                        ) : cctvConfig.protocol === 'hls' ? (
                          /* HLS via video element */
                          <video
                            ref={cctvVideoRef}
                            key={cctvStreamUrl}
                            src={cctvStreamUrl}
                            autoPlay
                            playsInline
                            muted
                            controls
                            style={{ width: '100%', height: '100%', maxHeight: '480px', objectFit: 'contain' }}
                            onError={() => { setCameraError('HLS stream failed to load. Check the URL and that the camera supports HLS.'); setIsCctvConnected(false); setIsCameraActive(false) }}
                          />
                        ) : (
                          /* HTTP / MJPEG via img element */
                          <>
                            <img
                              key={cctvStreamUrl}
                              src={cctvStreamUrl}
                              alt="CCTV Video Stream"
                              style={{ width: '100%', height: '100%', maxHeight: '480px', objectFit: 'contain' }}
                              onError={() => { setCameraError('MJPEG stream failed. Check the IP, port, path and credentials.'); setIsCctvConnected(false); setIsCameraActive(false) }}
                            />
                            {/* Live badge overlay */}
                            <div style={{ position: 'absolute', top: '1rem', left: '1rem', background: 'rgba(0,0,0,0.65)', backdropFilter: 'blur(4px)', color: '#22c55e', padding: '0.3rem 0.75rem', borderRadius: '9999px', fontSize: '0.75rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '0.4rem', border: '1px solid rgba(34,197,94,0.3)' }}>
                              <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#22c55e', display: 'inline-block' }} />
                              REC · LIVE CCTV
                            </div>
                          </>
                        )
                      ) : (
                        /* Not yet connected — placeholder */
                        <div style={{ textAlign: 'center', padding: '3rem 1.5rem', color: '#94a3b8' }}>
                          <div style={{ width: '4.5rem', height: '4.5rem', borderRadius: '50%', background: 'rgba(59,130,246,0.1)', color: 'var(--primary-600)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', marginBottom: '1rem' }}>
                            <Camera size={36} />
                          </div>
                          <h4 style={{ color: '#f8fafc', fontSize: '1.1rem', fontWeight: 700, marginBottom: '0.35rem' }}>CCTV Feed Not Connected</h4>
                          <p style={{ fontSize: '0.85rem', maxWidth: '400px', margin: '0 auto', color: '#94a3b8', lineHeight: 1.5 }}>
                            Fill in the camera details above and click <strong>Connect CCTV</strong> to start the live feed.
                          </p>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Viewport Action Toolbar */}
                <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1.25rem', flexWrap: 'wrap', alignItems: 'center' }}>
                  <button
                    className="btn btn-primary"
                    style={{ padding: '0.75rem 1.5rem', fontSize: '0.9rem', fontWeight: 600 }}
                    disabled={runningHc || (!isCameraActive)}
                    onClick={cameraMode === 'WEBCAM' ? handleCaptureAndHeadcount : handleRunHeadcount}
                    title={!isCameraActive ? (cameraMode === 'WEBCAM' ? 'Open the laptop camera first' : 'Connect the CCTV feed first') : ''}
                  >
                    <Aperture size={18} />
                    {runningHc ? 'Analyzing headcount...' : 'Capture Snapshot & Run Headcount'}
                  </button>

                  {isCameraActive && cameraMode === 'WEBCAM' && (
                    <button
                      className="btn btn-secondary"
                      style={{ padding: '0.75rem 1.25rem', fontSize: '0.9rem' }}
                      onClick={stopCamera}
                    >
                      <VideoOff size={16} /> Stop Camera
                    </button>
                  )}

                  {isCameraActive && cameraMode === 'CCTV' && (
                    <button
                      className="btn"
                      style={{ padding: '0.75rem 1.25rem', fontSize: '0.9rem', background: 'var(--status-absent)', color: '#fff' }}
                      onClick={handleDisconnectCctv}
                    >
                      <Unlink size={16} /> Disconnect CCTV
                    </button>
                  )}

                  {!activeSession && (
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                      Standalone camera test active — start an attendance session to compare against scanned ID cards.
                    </span>
                  )}
                </div>
              </div>

              {/* Snapshot Result Card */}
              {hcResult && (() => {
                const aiHeadcount = hcResult.headcount ?? hcResult.detected_count ?? hcResult.headcount_detected ?? 0
                const scannedIds = hcResult.scanned_id_count ?? hcResult.expected_count ?? hcResult.rfid_swipes_count ?? null
                const statusVal = (hcResult.status || 'STANDALONE_TEST').toUpperCase()
                const isMatch = statusVal === 'MATCH'
                const isProxy = statusVal === 'PROXY_ALERT' || statusVal === 'MISMATCH_FEWER'
                const isUnscanned = statusVal === 'UNSCANNED_STUDENTS' || statusVal === 'MISMATCH_MORE'

                const cardBorder = isMatch ? 'var(--status-present)' : isProxy ? 'var(--status-absent)' : isUnscanned ? '#d97706' : 'var(--primary-600)'
                const cardBg = isMatch ? 'var(--status-present-bg)' : isProxy ? 'var(--status-absent-bg)' : isUnscanned ? 'rgba(245, 158, 11, 0.08)' : 'var(--primary-50)'
                const titleColor = cardBorder
                const verdictTitle = hcResult.verdict_title || (isMatch ? 'No Proxy Detected — Attendance Verified & Ready to Download' : statusVal)
                const verdictMessage = hcResult.verdict_message || hcResult.notes || ''
                const annotatedImg = hcResult.annotated_image_base64 || snapshotPreview

                return (
                  <div className="card" style={{ padding: '1.5rem', marginBottom: '1.5rem', border: `2px solid ${cardBorder}`, background: cardBg }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '1rem' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: titleColor, fontWeight: 800, fontSize: '1.05rem' }}>
                        {isMatch ? <CheckCircle2 size={20} /> : isProxy || isUnscanned ? <AlertCircle size={20} /> : <Camera size={20} />}
                        <span>
                          {isMatch ? 'No Proxy Detected — Attendance Verified & Ready to Download' : verdictTitle}
                        </span>
                      </div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                        {fmtDateTime(hcResult.timestamp)}
                      </span>
                    </div>

                    {/* Verdict message + direct download when verified */}
                    {verdictMessage && (
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem', padding: '0.875rem 1rem', borderRadius: '0.5rem', background: 'var(--bg-card)', border: `1px solid ${cardBorder}`, marginBottom: '1.25rem' }}>
                        <span style={{ fontSize: '0.875rem', color: 'var(--text-primary)', fontWeight: 500, flex: 1 }}>
                          {verdictMessage}
                        </span>
                        {isMatch && (hcResult.session_id || activeSession?.id) && (
                          <button
                            className="btn btn-primary"
                            style={{ fontSize: '0.825rem', padding: '0.5rem 1rem', background: 'var(--status-present)', borderColor: 'var(--status-present)' }}
                            disabled={downloadingVerifiedCsv}
                            onClick={() => handleDownloadVerifiedReport(hcResult.session_id || activeSession?.id)}
                          >
                            <Download size={14} />
                            <span>{downloadingVerifiedCsv ? 'Downloading...' : 'Download Attendance Report'}</span>
                          </button>
                        )}
                      </div>
                    )}

                    {/* Metrics side-by-side + Annotated Snapshot */}
                    <div style={{ display: 'flex', gap: '1.5rem', alignItems: 'flex-start', flexWrap: 'wrap' }}>
                      {annotatedImg && (
                        <div style={{ width: '320px', maxWidth: '100%', borderRadius: '0.5rem', overflow: 'hidden', border: '1px solid var(--border-default)', background: '#0f172a', flexShrink: 0 }}>
                          <img src={annotatedImg} alt="AI Annotated Snapshot" style={{ width: '100%', height: 'auto', display: 'block', objectFit: 'contain' }} />
                          <div style={{ fontSize: '0.72rem', color: '#cbd5e1', padding: '0.35rem 0.6rem', textAlign: 'center' }}>
                            YOLO26 Annotated Detection Frame
                          </div>
                        </div>
                      )}
                      <div style={{ flex: 1, minWidth: '220px' }}>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(145px, 1fr))', gap: '0.75rem' }}>
                          <div style={{ background: 'var(--bg-card)', padding: '0.75rem 1rem', borderRadius: '0.375rem', border: '1px solid var(--border-default)' }}>
                            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', fontWeight: 600 }}>AI HEADCOUNT</div>
                            <div style={{ fontSize: '1.5rem', fontWeight: 900, color: titleColor }}>{aiHeadcount} Heads</div>
                          </div>
                          <div style={{ background: 'var(--bg-card)', padding: '0.75rem 1rem', borderRadius: '0.375rem', border: '1px solid var(--border-default)' }}>
                            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', fontWeight: 600 }}>SCANNED ID CARDS</div>
                            <div style={{ fontSize: '1.5rem', fontWeight: 900, color: 'var(--primary-600)' }}>
                              {scannedIds !== null ? `${scannedIds} Cards` : '—'}
                            </div>
                          </div>
                          <div style={{ background: 'var(--bg-card)', padding: '0.75rem 1rem', borderRadius: '0.375rem', border: '1px solid var(--border-default)' }}>
                            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', fontWeight: 600 }}>VERDICT STATUS</div>
                            <div style={{ fontSize: '0.95rem', fontWeight: 800, color: titleColor }}>{statusVal}</div>
                          </div>
                        </div>
                        {hcResult.notes && (
                          <div style={{ marginTop: '0.75rem', fontSize: '0.775rem', color: 'var(--text-secondary)' }}>
                            {hcResult.notes}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                )
              })()}

              {/* Timer Settings Card */}
              {hcSettings && (
                <div className="card" style={{ padding: '1.5rem', marginBottom: '1.5rem' }}>
                  <h3 style={{ fontWeight: 700, marginBottom: '1rem', fontSize: '1rem' }}>Auto Headcount Timer</h3>
                  <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'flex-end' }}>
                    <div style={{ flex: 1, minWidth: '180px' }}>
                      <label className="form-label">Interval (minutes)</label>
                      <input className="form-input" type="number" min={1} max={120} value={hcSettings.interval_minutes} onChange={(e) => setHcSettings((s) => ({ ...s, interval_minutes: parseInt(e.target.value) || 1 }))} />
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', paddingBottom: '0.5rem' }}>
                      <input type="checkbox" id="hc-enabled" checked={hcSettings.is_enabled} onChange={(e) => setHcSettings((s) => ({ ...s, is_enabled: e.target.checked }))} />
                      <label htmlFor="hc-enabled" style={{ fontSize: '0.875rem', fontWeight: 600 }}>Enabled</label>
                    </div>
                    <button className="btn btn-secondary" disabled={savingHcSettings} onClick={handleSaveHcSettings}>
                      {savingHcSettings ? 'Saving...' : 'Save Timer'}
                    </button>
                  </div>
                </div>
              )}

              {/* Headcount History */}
              <div className="card" style={{ padding: '1.5rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
                  <h3 style={{ fontWeight: 700, fontSize: '1rem' }}>Headcount Verification History</h3>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Latest snapshots</span>
                </div>
                {hcHistory.length === 0
                  ? <EmptyState icon={Camera} title="No Headcount Records" description="Open the camera and click Capture Snapshot to create the first record." />
                  : <DataTable columns={hcHistoryColumns} data={hcHistory} rowKey="id" />
                }
              </div>
            </div>
          )}

          {/* ════ VERIFICATION ════ */}
          {activeTab === 'verification' && (
            <div>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, marginBottom: '1.5rem' }}>Verification History</h2>
              {verificationLoading ? <Loading message="Loading logs..." /> : verificationLogs.length === 0
                ? <EmptyState icon={ShieldAlert} title="No Verification Logs" description="Logs appear here after headcount detects discrepancies." />
                : <DataTable columns={verificationColumns} data={verificationLogs} rowKey="id" />
              }
              {reviewDialog && (
                <ConfirmDialog title="Review Verification Discrepancy" message={`Session #${reviewDialog.session_id} · RFID: ${reviewDialog.rfid_count} · Camera: ${reviewDialog.camera_count} · Gap: ${reviewDialog.discrepancy_count}`} onConfirm={handleReview} onCancel={() => setReviewDialog(null)} confirmLabel={submittingReview ? 'Submitting...' : 'Submit Review'} confirmDisabled={submittingReview}>
                  <div className="form-group" style={{ marginTop: '0.75rem' }}>
                    <label className="form-label">Resolution</label>
                    <select className="form-input" value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)}>
                      <option value="RESOLVED_VALID">Resolved — Count is valid, no issue</option>
                      <option value="RESOLVED_PROXY_CONFIRMED">Resolved — Proxy attendance confirmed</option>
                      <option value="RESOLVED_HARDWARE_GLITCH">Resolved — Hardware / Camera glitch</option>
                    </select>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Review Notes *</label>
                    <textarea className="form-input" rows={3} placeholder="Describe your finding..." value={reviewNotes} onChange={(e) => setReviewNotes(e.target.value)} style={{ resize: 'vertical' }} />
                  </div>
                </ConfirmDialog>
              )}
            </div>
          )}

          {/* ════ REPORTS ════ */}
          {activeTab === 'reports' && (() => {
            const sensorReports = generatedReports.filter((r) => r.report_type === 'sensor')
            const manualReports = generatedReports.filter((r) => r.report_type === 'manual')

            const renderReportCard = (rep) => {
              const isSensor = rep.report_type === 'sensor'
              const repKey = rep.report_key || `${rep.report_type}-${rep.id}`
              const isLatestHighlighted = selectedGeneratedId === repKey
              const accent = isSensor ? '#0891b2' : 'var(--primary-600)'
              const accentBg = isSensor ? 'rgba(6, 182, 212, 0.12)' : 'var(--primary-50)'
              const copyLabel = isSensor ? 'Copy Sensor Attendance' : 'Copy Manual Attendance'
              const exportLabel = isSensor ? 'Export Sensor CSV' : 'Export Manual CSV'

              return (
                <div
                  key={repKey}
                  className="card"
                  style={{
                    padding: '1.125rem 1.25rem',
                    border: isLatestHighlighted
                      ? `2px solid ${accent}`
                      : '1px solid var(--border-default)',
                    background: isLatestHighlighted ? 'var(--bg-hover)' : 'var(--bg-card)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '0.75rem',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem' }}>
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                        <span style={{ fontWeight: 800, fontSize: '0.95rem', color: 'var(--text-primary)' }}>
                          {isSensor ? `Session #${rep.session_id}` : `Manual Report #${rep.id}`} · {rep.section}
                        </span>
                        <span style={{ fontSize: '0.72rem', fontWeight: 700, padding: '0.15rem 0.5rem', borderRadius: '9999px', background: accentBg, color: accent }}>
                          {isSensor ? 'Sensor' : 'Manual'}
                        </span>
                        {isLatestHighlighted && (
                          <span style={{ fontSize: '0.7rem', fontWeight: 800, padding: '0.15rem 0.5rem', borderRadius: '9999px', background: 'var(--status-present)', color: '#fff' }}>
                            READY TO DOWNLOAD
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: '0.825rem', color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
                        {rep.subject ? `${rep.subject} · ` : ''}Date: <strong>{rep.date}</strong>
                      </div>
                    </div>

                    <div style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                      {rep.attendance_percentage}% Attendance
                    </div>
                  </div>

                  {/* Metrics Row */}
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', fontSize: '0.8rem', padding: '0.625rem 0.875rem', borderRadius: '0.5rem', background: 'var(--bg-base)', border: '1px solid var(--border-default)' }}>
                    <span style={{ color: 'var(--text-secondary)' }}>Total: <strong>{rep.total_students}</strong></span>
                    <span style={{ color: 'var(--status-present)', fontWeight: 700 }}>Present: {rep.present_count}</span>
                    <span style={{ color: 'var(--status-absent)', fontWeight: 700 }}>Absent: {rep.absent_count}</span>
                    {isSensor && rep.ai_headcount !== null && rep.ai_headcount !== undefined && (
                      <span style={{ color: '#0891b2', fontWeight: 700 }}>AI Headcount: {rep.ai_headcount}</span>
                    )}
                    <span style={{ marginLeft: 'auto', fontFamily: 'var(--font-mono)', fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                      {rep.filename}
                    </span>
                  </div>

                  {/* Action Buttons */}
                  <div style={{ display: 'flex', gap: '0.625rem', flexWrap: 'wrap' }}>
                    <button
                      className="btn btn-primary"
                      style={{ flex: '1 1 160px', fontSize: '0.825rem' }}
                      disabled={exportingReportId === repKey}
                      onClick={() => handleExportGeneratedCSV(rep)}
                    >
                      <Download size={14} /> {exportingReportId === repKey ? 'Exporting...' : exportLabel}
                    </button>
                    <button
                      className="btn btn-secondary"
                      style={{ flex: '1 1 160px', fontSize: '0.825rem' }}
                      disabled={loadingReportId === repKey}
                      onClick={() => handleCopyGeneratedReport(rep)}
                    >
                      <Copy size={14} /> {copiedReportId === repKey ? '✓ Copied!' : loadingReportId === repKey ? 'Loading...' : copyLabel}
                    </button>
                  </div>
                </div>
              )
            }

            return (
              <div style={{ maxWidth: '1040px' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div>
                    <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0 }}>Attendance Reports</h2>
                    <p style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', marginTop: '0.25rem' }}>
                      Completed Sensor and Manual Attendance reports are generated automatically and ready for CSV download
                    </p>
                  </div>
                  <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', gap: '0.35rem', background: 'var(--bg-hover)', padding: '0.25rem', borderRadius: '0.5rem', border: '1px solid var(--border-default)' }}>
                      {[
                        { id: 'all', label: `All (${generatedReports.length})` },
                        { id: 'sensor', label: `Sensor (${sensorReports.length})` },
                        { id: 'manual', label: `Manual (${manualReports.length})` },
                      ].map((tab) => (
                        <button
                          key={tab.id}
                          className={`btn ${activeReportSubTab === tab.id ? 'btn-primary' : 'btn-secondary'}`}
                          style={{ fontSize: '0.775rem', padding: '0.35rem 0.75rem' }}
                          onClick={() => setActiveReportSubTab(tab.id)}
                        >
                          {tab.label}
                        </button>
                      ))}
                    </div>
                    <button
                      className="btn btn-secondary"
                      style={{ fontSize: '0.825rem' }}
                      onClick={fetchGeneratedReports}
                      disabled={loadingGenerated}
                    >
                      <RefreshCw size={14} style={loadingGenerated ? { animation: 'spin 1s linear infinite' } : {}} /> Refresh
                    </button>
                  </div>
                </div>

                {loadingGenerated && generatedReports.length === 0 ? (
                  <Loading message="Loading generated reports..." />
                ) : (
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: activeReportSubTab === 'all' ? 'repeat(auto-fit, minmax(420px, 1fr))' : '1fr',
                      gap: '1.5rem',
                      marginBottom: '1.5rem',
                    }}
                  >
                    {/* 1. Automatic / Sensor Attendance Reports */}
                    {(activeReportSubTab === 'all' || activeReportSubTab === 'sensor') && (
                      <div className="card" style={{ padding: '1.35rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', marginBottom: '1rem', paddingBottom: '0.75rem', borderBottom: '1px solid var(--border-default)' }}>
                          <div style={{ width: '2.25rem', height: '2.25rem', borderRadius: '0.5rem', background: 'rgba(6, 182, 212, 0.12)', color: '#0891b2', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                            <Scan size={18} />
                          </div>
                          <div>
                            <h3 style={{ fontSize: '1rem', fontWeight: 700, margin: 0, color: 'var(--text-primary)' }}>
                              Automatic / Sensor Attendance Reports
                            </h3>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                              Generated when Sensor Attendance is completed (`method = &quot;sensor&quot;`)
                            </span>
                          </div>
                        </div>

                        {sensorReports.length === 0 ? (
                          <EmptyState
                            icon={Scan}
                            title="No Sensor Reports Yet"
                            description="Start a sensor session and click Complete Attendance to auto-generate a Sensor Attendance Report."
                          />
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
                            {sensorReports.map(renderReportCard)}
                          </div>
                        )}
                      </div>
                    )}

                    {/* 2. Manual Attendance Reports */}
                    {(activeReportSubTab === 'all' || activeReportSubTab === 'manual') && (
                      <div className="card" style={{ padding: '1.35rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', marginBottom: '1rem', paddingBottom: '0.75rem', borderBottom: '1px solid var(--border-default)' }}>
                          <div style={{ width: '2.25rem', height: '2.25rem', borderRadius: '0.5rem', background: 'var(--primary-50)', color: 'var(--primary-600)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                            <Edit3 size={18} />
                          </div>
                          <div>
                            <h3 style={{ fontSize: '1rem', fontWeight: 700, margin: 0, color: 'var(--text-primary)' }}>
                              Manual Attendance Reports
                            </h3>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                              Generated when Manual Attendance is completed (`method = &quot;manual&quot;`)
                            </span>
                          </div>
                        </div>

                        {manualReports.length === 0 ? (
                          <EmptyState
                            icon={Edit3}
                            title="No Manual Reports Yet"
                            description="Open Manual Attendance, mark section students, and click Complete Attendance to auto-generate a report."
                          />
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
                            {manualReports.map(renderReportCard)}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {reportText && (
                  <div className="card" style={{ padding: '1.25rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.625rem' }}>
                      <span style={{ fontSize: '0.825rem', color: 'var(--text-muted)', fontWeight: 700 }}>
                        {reportPreviewTitle || 'Report Preview'}
                      </span>
                      <button
                        className="btn btn-secondary"
                        style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem' }}
                        onClick={() => setReportText('')}
                      >
                        Clear Preview
                      </button>
                    </div>
                    <pre style={{ fontFamily: 'var(--font-mono)', fontSize: '0.8rem', whiteSpace: 'pre-wrap', color: 'var(--text-secondary)', lineHeight: 1.6, background: 'var(--bg-hover)', padding: '1rem', borderRadius: '0.375rem', border: '1px solid var(--border-default)', margin: 0 }}>{reportText}</pre>
                  </div>
                )}
              </div>
            )
          })()}

          {/* ════ PROFILE ════ */}
          {activeTab === 'profile' && (
            <div style={{ maxWidth: '640px' }}>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, marginBottom: '1.5rem' }}>Faculty Profile</h2>
              {profileLoading ? <Loading message="Loading profile..." /> : (
                <div className="card" style={{ padding: '2rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '1.25rem', marginBottom: '2rem' }}>
                    <div style={{ width: '5rem', height: '5rem', borderRadius: '1.25rem', background: 'linear-gradient(135deg, var(--primary-600), #06b6d4)', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: 'var(--shadow-md)' }}>
                      <GraduationCap size={36} />
                    </div>
                    <div>
                      <h2 style={{ fontSize: '1.5rem', fontWeight: 800 }}>{teacherProfile?.name || user?.name || '—'}</h2>
                      <p style={{ color: 'var(--text-secondary)', fontSize: '0.875rem' }}>Faculty / Instructor</p>
                    </div>
                  </div>
                  {teacherProfile ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
                      {[
                        { label: 'Full Name', value: teacherProfile.name, icon: User },
                        { label: 'Employee ID', value: teacherProfile.employee_id, mono: true, icon: IdCard },
                        { label: 'Email', value: teacherProfile.email, icon: Activity },
                        { label: 'Department', value: teacherProfile.department, icon: Building },
                        { label: 'Designation', value: teacherProfile.designation, icon: GraduationCap },
                      ].map(({ label, value, mono, icon: Icon }) => (
                        <div key={label} style={{ display: 'flex', alignItems: 'center', gap: '1rem', padding: '0.875rem 1rem', borderRadius: '0.5rem', background: 'var(--bg-hover)', border: '1px solid var(--border-default)' }}>
                          <div style={{ width: '2rem', height: '2rem', borderRadius: '0.375rem', background: 'var(--primary-50)', color: 'var(--primary-600)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                            <Icon size={16} />
                          </div>
                          <div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>{label}</div>
                            <div style={{ fontSize: '0.95rem', fontWeight: 600, fontFamily: mono ? 'var(--font-mono)' : undefined, color: value ? 'var(--text-primary)' : 'var(--text-muted)' }}>{value || 'Not on record'}</div>
                          </div>
                        </div>
                      ))}
                      <div style={{ marginTop: '1.25rem', paddingTop: '1.25rem', borderTop: '1px solid var(--border-default)', display: 'flex', justifyContent: 'flex-start' }}>
                        <button
                          className="btn btn-secondary"
                          style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.875rem' }}
                          onClick={() => setPasswordModalOpen(true)}
                        >
                          <KeyRound size={16} style={{ color: 'var(--primary-600)' }} />
                          <span>Change Account Password</span>
                        </button>
                      </div>
                    </div>
                  ) : <EmptyState icon={User} title="Profile Not Found" description="Could not load profile from server." />}
                </div>
              )}
            </div>
          )}

          {/* ════ SETTINGS ════ */}
          {activeTab === 'settings' && (
            <div style={{ maxWidth: '640px' }}>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, marginBottom: '1.5rem' }}>System Settings</h2>
              {settingsLoading ? <Loading message="Loading settings..." /> : settingsData ? (
                <div className="card" style={{ padding: '1.75rem' }}>
                  <h3 style={{ fontWeight: 700, marginBottom: '1.25rem' }}>Headcount Timer & Camera</h3>
                  <div className="form-group">
                    <label className="form-label">Auto Headcount Interval (minutes)</label>
                    <input className="form-input" type="number" min={1} max={120} value={settingsData.interval_minutes} onChange={(e) => setSettingsData((s) => ({ ...s, interval_minutes: parseInt(e.target.value) || 1 }))} />
                  </div>
                  <div className="form-group" style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                    <input type="checkbox" id="settings-enabled" checked={settingsData.is_enabled} onChange={(e) => setSettingsData((s) => ({ ...s, is_enabled: e.target.checked }))} />
                    <label htmlFor="settings-enabled" style={{ fontSize: '0.875rem', fontWeight: 600 }}>Enable automatic headcount timer</label>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Camera Source</label>
                    <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '0.75rem' }}>
                      {['WEBCAM', 'RTSP_CCTV'].map((type) => (
                        <label key={type} style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.875rem', fontWeight: 600, cursor: 'pointer' }}>
                          <input type="radio" name="camera_type" value={type} checked={settingsData.camera_type === type} onChange={(e) => setSettingsData((s) => ({ ...s, camera_type: e.target.value }))} />
                          {type === 'WEBCAM' ? '💻 Laptop Webcam' : '📡 CCTV / RTSP'}
                        </label>
                      ))}
                    </div>
                    <input className="form-input" type="text" placeholder={settingsData.camera_type === 'WEBCAM' ? 'Camera index: 0, 1, 2...' : 'rtsp://user:pass@192.168.1.100:554/stream'} value={settingsData.camera_source} onChange={(e) => setSettingsData((s) => ({ ...s, camera_source: e.target.value }))} style={{ fontFamily: 'var(--font-mono)' }} />
                  </div>
                  {settingsData.camera_type === 'RTSP_CCTV' && (
                    <>
                      <div className="form-group">
                        <label className="form-label">RTSP Username</label>
                        <input className="form-input" type="text" value={settingsData.rtsp_username || ''} onChange={(e) => setSettingsData((s) => ({ ...s, rtsp_username: e.target.value }))} placeholder="admin" />
                      </div>
                      <div className="form-group">
                        <label className="form-label">RTSP Password</label>
                        <input className="form-input" type="password" value={settingsData.rtsp_password_masked || ''} onChange={(e) => setSettingsData((s) => ({ ...s, rtsp_password_masked: e.target.value }))} placeholder="Password (masked)" />
                      </div>
                    </>
                  )}
                  <button className="btn btn-primary" style={{ width: '100%', padding: '0.875rem', marginTop: '0.5rem' }} disabled={savingSettings} onClick={handleSaveSettings}>
                    <Settings size={16} /> {savingSettings ? 'Saving...' : 'Save Settings'}
                  </button>
                </div>
              ) : <EmptyState icon={Settings} title="Settings Not Found" description="Could not load settings from server." />}
            </div>
          )}
        </main>
      </div>

      <ChangePasswordModal
        isOpen={passwordModalOpen}
        onClose={() => setPasswordModalOpen(false)}
      />
    </div>
  )
}
