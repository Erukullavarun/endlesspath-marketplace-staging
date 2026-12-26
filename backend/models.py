from pydantic import model_validator, BaseModel, Field, EmailStr, StrictBool, StrictInt
from typing import Optional, List, Literal
from datetime import datetime
from enum import Enum

class UserRole(str, Enum):
    CUSTOMER = "customer"
    PROVIDER = "provider"
    ADMIN = "admin"

class BookingStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    ON_THE_WAY = "on_the_way"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"

class ProviderStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    BLOCKED = "blocked"

class PaymentStatus(str, Enum):
    CREATED = "created"
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"

class UserRegister(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=7, max_length=20)
    role: Literal["customer", "provider"]
    service_category: Optional[str] = None
    experience_years: Optional[int] = Field(default=None, ge=0, le=100)
    description: Optional[str] = None

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    phone: str
    role: UserRole
    credits: int = 5
    is_active: bool = True
    provider_status: Optional[str] = None
    created_at: str

class ServiceCategoryCreate(BaseModel):
    name: str
    description: str
    icon: Optional[str] = None
    sub_services: Optional[List[str]] = None

class ServiceCategoryResponse(BaseModel):
    id: str
    name: str
    description: str
    icon: Optional[str] = None
    service_count: int = 0
    sub_services: Optional[List[str]] = None

class ServiceCreate(BaseModel):
    title: str = Field(min_length=1,max_length=150)
    description: str = Field(min_length=1,max_length=2000)
    category_id: str
    price: float = Field(ge=0,allow_inf_nan=False)
    duration_minutes: int = Field(gt=0, le=1440)
    location: str = Field(min_length=1,max_length=150)

class ServiceVisibility(BaseModel):
    is_active: bool

class ServiceResponse(BaseModel):
    id: str
    provider_id: str
    provider_name: str
    title: str
    description: str
    category_id: str
    category_name: str
    price: float
    duration_minutes: int
    location: str
    rating: float = 0.0
    reviews_count: int = 0
    is_active: bool = True
    created_at: str

class BookingCreate(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def no_coupon_checkout(cls, data):
        if isinstance(data, dict) and any(str(key).lower().startswith("coupon") for key in data):
            raise ValueError("Coupon quotes cannot be redeemed at checkout yet")
        return data

    service_id: str
    scheduled_date: str
    notes: Optional[str] = Field(default=None, max_length=2000)
    service_address: Optional[str] = Field(default=None, max_length=500)
    allow_partner_reassignment: StrictBool = False
    payment_method: Optional[Literal["cash"]] = None
    dispatch_preference: Literal["selected_provider","matched_partners"] = "selected_provider"
    dispatch_request_key: Optional[str] = Field(default=None, min_length=16, max_length=128,pattern=r"^[A-Za-z0-9_-]+$")

class BookingResponse(BaseModel):
    id: str
    customer_id: str
    customer_name: str
    service_id: str
    service_title: str
    provider_id: Optional[str] = None
    provider_name: Optional[str] = None
    status: BookingStatus
    scheduled_date: str
    notes: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    tracking_reference: Optional[str] = None
    payment_status: str = "unpaid"
    payment_mode: Optional[str] = None
    price: Optional[float] = None
    cash_expected_amount_paise: Optional[int] = None
    service_address: Optional[str] = None
    timeline: List[dict] = Field(default_factory=list)
    provider_location: Optional[dict] = None
    foreground_tracking_allowed: bool = False
    location_sharing_blocked: bool = False
    provider_work_allowed: Optional[bool] = None
    provider_access_restricted: bool = False
    assigned_provider_available: Optional[bool] = None
    customer_job_pin: Optional[dict] = None
    provider_live_location: Optional[dict] = None
    allow_partner_reassignment: bool = False
    partner_assigned_by_admin: bool = False
    dispatch_preference: Literal["selected_provider","matched_partners"] = "selected_provider"
    dispatch_state: Optional[str] = None
    commission_breakdown: Optional[dict] = None

class BookingAssignmentRequest(BaseModel):
    target_service_id: str = Field(min_length=1, max_length=128)
    expected_provider_id: str = Field(min_length=1, max_length=128)
    expected_assignment_version: StrictInt = Field(ge=0, le=100)

class ProviderLocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    consent: Literal[True]

class BookingStatusUpdate(BaseModel):
    status: BookingStatus

class ReviewCreate(BaseModel):
    booking_id: str
    rating: int = Field(ge=1, le=5)
    comment: Optional[str] = None

class ReviewResponse(BaseModel):
    id: str
    booking_id: str
    customer_name: str
    provider_id: str
    rating: int
    comment: Optional[str] = None
    created_at: str

class SubscriptionCreate(BaseModel):
    plan_type: Literal["monthly", "yearly"]
    amount: float = Field(gt=0)
    payment_id: str

class SubscriptionResponse(BaseModel):
    id: str
    user_id: str
    plan_type: str
    amount: float
    start_date: str
    end_date: str
    is_active: bool
    payment_id: Optional[str] = None

class PaymentCreate(BaseModel):
    amount: int = Field(gt=0)
    currency: Literal["INR"] = "INR"
    purpose: str
    reference_id: Optional[str] = None

class PaymentResponse(BaseModel):
    id: str
    user_id: str
    order_id: str
    amount: int
    currency: str
    status: PaymentStatus
    purpose: str
    reference_id: Optional[str] = None
    created_at: str

class PaymentVerify(BaseModel):
    payment_id: str
    order_id: str
    signature: str
