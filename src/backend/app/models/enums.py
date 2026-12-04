"""Fixed vocabularies shared by the models and the components.

They live here, in shared code, so a table column or CHECK can use the same values as the API.
"""

from enum import IntEnum, StrEnum


class Language(StrEnum):
    JA = "ja"
    ZH = "zh"
    FR = "fr"
    DE = "de"
    KO = "ko"
    ES = "es"


class PointsSourceType(StrEnum):
    """Sources that can award points to a student."""

    LOCATION = "location"
    DAILY_CHALLENGE = "daily_challenge"
    STREAK_MILESTONE = "streak_milestone"


class DailyChallengeType(StrEnum):
    """Types of daily challenges available to students."""

    COMPLETION = "completion"
    DIFFICULTY = "difficulty"


class AchievementCategory(StrEnum):
    """Categories of unlockable achievements."""

    LEARNING = "learning"
    STREAK = "streak"
    DIFFICULTY = "difficulty"


class Difficulty(IntEnum):
    """The level a student picks when starting a game; the game plays the clues of that level.

    - 1 Basic: all 5 locations of a game are in one building; the clue says the room number.
    - 2 Advancing: locations in any building; the clue gives directions to the room.
    - 3 Challenging: locations in any building; the clue is a short story about the room.
    """

    BASIC = 1
    ADVANCING = 2
    CHALLENGING = 3


class DifficultySuggestion(StrEnum):
    EASIER = "suggest_easier"
    HARDER = "suggest_harder"


class FeedbackCode(StrEnum):
    NAV_START = "NAV_START"
    NAV_GETTING_CLOSER = "NAV_GETTING_CLOSER"
    NAV_GETTING_FARTHER = "NAV_GETTING_FARTHER"
    NAV_KEEP_GOING = "NAV_KEEP_GOING"
    NAV_VERY_CLOSE = "NAV_VERY_CLOSE"
    NAV_ARRIVED = "NAV_ARRIVED"
    NAV_GPS_WEAK = "NAV_GPS_WEAK"
    VERIFY_START = "VERIFY_START"
    VERIFY_SUCCESS = "VERIFY_SUCCESS"
    VERIFY_UNCLEAR = "VERIFY_UNCLEAR"
    VERIFY_NO_MATCH = "VERIFY_NO_MATCH"
    VERIFY_EXHAUSTED = "VERIFY_EXHAUSTED"
    SESSION_COMPLETE = "SESSION_COMPLETE"


class VerificationType(StrEnum):
    """How Stage 2 checks that the student found a location; other types are Future Work."""

    ROOM_NUMBER = "room_number"  # OCR reads the room-number sign


class PhotoResult(StrEnum):
    """What the decision table makes of one photo (spec, Stage 2: Verification)."""

    MATCH = "match"
    UNCLEAR = "unclear"
    NO_MATCH = "no_match"


class PhotoAttemptStatus(StrEnum):
    """Where one photo upload is in its OCR run (spec, Stage 2: Verification)."""

    PROCESSING = "processing"  # reserved and committed before OCR starts
    DONE = "done"  # has a result; counts as an attempt
    ERROR = "error"  # server error or timed out; releases its attempt


class AudioSourceType(StrEnum):
    UPLOADED = "uploaded"  # recorded and uploaded by a content manager
    AI_GENERATED = "ai_generated"  # TTS when the location is drawn (Future Work, spec AudioService)


class AudioReportReason(StrEnum):
    """Why a student reported a clue recording or a feedback phrase (spec, D4 audio_reports)."""

    CANNOT_HEAR = "cannot_hear"
    WRONG_CONTENT = "wrong_content"
    DOES_NOT_PLAY = "does_not_play"
    OTHER = "other"


class AudioReportStatus(StrEnum):
    """Whether a content manager has dealt with an audio problem report yet."""

    OPEN = "open"
    RESOLVED = "resolved"  # the audio was replaced or checked


class UserRole(StrEnum):
    STUDENT = "student"
    STAFF = "staff"  # teachers; a TA is a class_staff row, not a role
    ADMIN = "admin"


class ClassStaffRole(StrEnum):
    OWNER = "owner"
    ASSISTANT = "assistant"


class InvitationStatus(StrEnum):
    """Where an owner's invitation to assist a class stands."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    CANCELLED = "cancelled"  # the owner withdrew it before it was answered
    EXPIRED = "expired"  # not answered within INVITATION_TTL


class EnrollmentEndReason(StrEnum):
    LEFT = "left"  # the student left; they can rejoin later with a code
    REMOVED = "removed"  # by the owner; can't rejoin with a code, but the owner can restore
    ARCHIVED = "archived"


class EnrollmentStatus(StrEnum):
    ACTIVE = "active"
    LEFT = EnrollmentEndReason.LEFT
    REMOVED = EnrollmentEndReason.REMOVED
    ARCHIVED = EnrollmentEndReason.ARCHIVED


class SessionState(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"  # all 5 locations finished
    ABANDONED = "abandoned"  # ended early, see SessionEndReason


class SessionEndReason(StrEnum):
    QUIT = "quit"
    RESET = "reset"
    # no game action for SESSION_IDLE_EXPIRY_HOURS
    EXPIRED = "expired"
    CLASS_CLOSED = "class_closed"  # the class was archived, or the student left or was removed


class LocationStatus(StrEnum):
    PENDING = "pending"
    NAVIGATING = "navigating"  # Stage 1
    VERIFYING = "verifying"  # Stage 2
    COMPLETED = "completed"
    FAILED = "failed"  # out of photo attempts
    SKIPPED = "skipped"  # see SkipReason


class SkipReason(StrEnum):
    SESSION_ENDED = "session_ended"  # quit, reset, expiry or class closed before it was played
    DEACTIVATED = "deactivated"  # a content manager deactivated the location
    # replaced by a shuffle: the row stays with its photo attempts but is no longer a result
    SHUFFLED = "shuffled"


class ArrivalOverride(StrEnum):
    GPS_UNAVAILABLE = "gps_unavailable"


class EmailKind(StrEnum):
    """Mail the outbox can send. Link tokens use the same names, except notice and invitation."""

    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"
    SET_PASSWORD = "set_password"
    CHANGE_EMAIL = "change_email"
    EMAIL_CHANGED_NOTICE = "email_changed_notice"
    TA_INVITATION = "ta_invitation"


class EmailStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class AuditAction(StrEnum):
    """Changes an admin makes, recorded in admin_audit_log once they succeed."""

    CREATE_STAFF = "create_staff"
    DEACTIVATE = "deactivate"
    REACTIVATE = "reactivate"
    CHANGE_CONTENT_RIGHTS = "change_content_rights"
    SEND_RESET_LINK = "send_reset_link"
    TRANSFER_CLASS = "transfer_class"
    CHANGE_EMAIL = "change_email"
    # privacy requests
    EXPORT_USER = "export_user"
    DELETE_USER = "delete_user"
