from enum import Enum


class ApplicationStatus(str, Enum):
    WISHLIST = "wishlist"
    APPLIED = "applied"
    SCREENING = "screening"
    INTERVIEWING = "interviewing"
    OFFER = "offer"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


# Statuses after which an application is no longer "in play"
CLOSED_STATUSES = {
    ApplicationStatus.ACCEPTED,
    ApplicationStatus.REJECTED,
    ApplicationStatus.WITHDRAWN,
}

# Statuses that mean the employer has responded in some way
RESPONDED_STATUSES = {
    ApplicationStatus.SCREENING,
    ApplicationStatus.INTERVIEWING,
    ApplicationStatus.OFFER,
    ApplicationStatus.ACCEPTED,
    ApplicationStatus.REJECTED,
}


class JobType(str, Enum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    FREELANCE = "freelance"


class InterviewType(str, Enum):
    PHONE = "phone"
    VIDEO = "video"
    TECHNICAL = "technical"
    HR = "hr"
    BEHAVIORAL = "behavioral"
    ONSITE = "onsite"
    OTHER = "other"


class InterviewStatus(str, Enum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class NotificationType(str, Enum):
    REMINDER = "reminder"
    STATUS_CHANGE = "status_change"
    INTERVIEW = "interview"
    SYSTEM = "system"
