from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class TelegramAuth(InputModel):
    init_data: str = Field(min_length=1, max_length=16384)


class PasswordLogin(InputModel):
    login: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

    @field_validator('login', mode='before')
    @classmethod
    def normalize_login(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class OwnerCredentials(PasswordLogin):
    login: str = Field(pattern=r'^[a-z0-9][a-z0-9_.-]{2,63}$', max_length=64)
    password: str = Field(min_length=12, max_length=128)

    @field_validator('password')
    @classmethod
    def reject_blank_password(cls, value):
        if not value.strip():
            raise ValueError('Haslo nie moze skladac sie tylko ze spacji.')
        return value


class BookingCreate(InputModel):
    service_id: int = Field(gt=0, strict=True)
    therapist_id: int = Field(gt=0, strict=True)
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    time: str = Field(pattern=r'^\d{2}:\d{2}$')
    note: str = Field(default='', max_length=500)
    zone_ids: list[str] | None = Field(default=None, min_length=1, max_length=40)
    hold_id: str | None = Field(default=None, max_length=64)


class HoldCreate(InputModel):
    service_id: int = Field(gt=0, strict=True)
    therapist_id: int = Field(gt=0, strict=True)
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    time: str = Field(pattern=r'^\d{2}:\d{2}$')
    zone_ids: list[str] | None = Field(default=None, min_length=1, max_length=40)


class QuoteCreate(InputModel):
    service_id: int = Field(gt=0, strict=True)
    zone_ids: list[str] | None = Field(default=None, min_length=1, max_length=40)


class ZoneEdit(InputModel):
    name: str = Field(min_length=2, max_length=80)
    duration_minutes: int = Field(ge=5, le=120, multiple_of=5, strict=True)
    active: bool = True
    sort_order: int = Field(default=0, ge=0, le=1000)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        if len(value.strip()) < 2:
            raise ValueError('Nazwa musi mieć co najmniej 2 znaki.')
        return value.strip()


class ZoneCreate(ZoneEdit):
    id: str = Field(pattern=r'^[a-z][a-z0-9_]{1,39}$')


class PresetEdit(InputModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    price: int = Field(ge=0, le=10000, strict=True)
    category: str = Field(min_length=2, max_length=60)
    icon: Literal['lotus', 'hands', 'spark', 'stones', 'leaf', 'wave', 'body'] = 'lotus'
    zone_ids: list[str] = Field(min_length=1, max_length=40)
    active: bool = True

    @field_validator('name', 'description', 'category')
    @classmethod
    def clean_text(cls, value):
        if len(value.strip()) < 2:
            raise ValueError('Wpisz co najmniej 2 znaki.')
        return value.strip()


class PolicyEdit(InputModel):
    price_per_minute: int = Field(ge=1, le=100, strict=True)
    slot_step: Literal[5, 10, 15, 30, 60]
    lead_minutes: int = Field(ge=0, le=1440, strict=True)
    horizon_days: int = Field(ge=7, le=180, strict=True)
    hold_minutes: int = Field(ge=1, le=15, strict=True)


class ScheduleEdit(InputModel):
    therapist_id: int = Field(gt=0, strict=True)
    weekday: int = Field(ge=0, le=6, strict=True)
    start_minute: int = Field(ge=0, le=1435, multiple_of=5, strict=True)
    end_minute: int = Field(ge=5, le=1440, multiple_of=5, strict=True)
    enabled: bool = True


class TherapistEdit(InputModel):
    name: str = Field(min_length=2, max_length=100)
    specialty: str = Field(min_length=2, max_length=180)
    initials: str = Field(min_length=1, max_length=4)
    active: bool = True

    @field_validator('name', 'specialty', 'initials')
    @classmethod
    def clean_text(cls, value):
        if not value.strip():
            raise ValueError('Wpisz tekst.')
        return value.strip()


class PhotoUpload(InputModel):
    image: str = Field(min_length=1, max_length=2800000)


class ContactMessage(InputModel):
    message: str = Field(min_length=1, max_length=1500)


class AccessDecision(InputModel):
    status: Literal['approved', 'rejected']


class DayOffEdit(InputModel):
    therapist_id: int = Field(gt=0, strict=True)
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    off: bool = True


class UserView(BaseModel):
    id: int
    name: str
    demo: bool
    admin: bool = False


class AuthResponse(BaseModel):
    access_token: str
    token_type: Literal['bearer'] = 'bearer'
    expires_in: int = 43200
    user: UserView


class ZoneView(BaseModel):
    id: str
    name: str
    duration_minutes: int
    active: bool
    sort_order: int


class ServiceView(BaseModel):
    id: int
    name: str
    description: str
    duration: int
    price: int
    category: str
    icon: str
    zones: list[str]
    active: bool = True


class TherapistView(BaseModel):
    id: int
    name: str
    specialty: str
    initials: str
    photo_url: str = ''
    active: bool = True


class AvailabilityView(BaseModel):
    date: str
    timezone: str
    slots: list[str]
    duration: int
    price: int


class BookingView(BaseModel):
    id: str
    date: str
    time: str
    end_time: str
    duration: int
    price: int
    status: Literal['confirmed', 'cancelled']
    past: bool
    started: bool
    service: str
    service_id: int
    therapist: str
    therapist_id: int
    note: str
    zones: list[dict] = Field(default_factory=list)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list | dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail

