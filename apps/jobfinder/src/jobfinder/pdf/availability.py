"""When a vacancy's tailored resume can be downloaded (spec #30, R1, R9).

One predicate for the run page's button and for the download route, so they never disagree. The
run page reads every resume of the run and the TTL removal lags, so `expire_at` is checked here.
"""

from datetime import datetime

from jobfinder.domain.resumes import StoredResume
from jobfinder.domain.vacancies import ResumeStatus, Vacancy


def pdf_available(vacancy: Vacancy, stored: StoredResume | None, now: datetime) -> bool:
    return (
        vacancy.resume_status == ResumeStatus.PREPARED
        and stored is not None
        and stored.truthful
        and stored.resume is not None
        and stored.expire_at > now
    )
