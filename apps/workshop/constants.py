# apps/workshop/constants.py

ITEM_STATUS_DRAFT = "draft"
ITEM_STATUS_PENDING = "pending"

ITEM_STATUS_WORKSHOP_QUEUE = "workshop_queue"
ITEM_STATUS_MANUFACTURING = "manufacturing"

ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION = "pending_supplier_registration"
ITEM_STATUS_AWAITING_SUPPLIER = "awaiting_supplier"
ITEM_STATUS_RECEIVED_FROM_SUPPLIER = "received_from_supplier"

ITEM_STATUS_READY_FOR_FITTING = "ready_for_fitting"
ITEM_STATUS_FITTING_COMPLETED = "fitting_completed"

ITEM_STATUS_QC_PENDING = "qc_pending"
ITEM_STATUS_NEEDS_REVISION = "needs_revision"
ITEM_STATUS_QC_APPROVED = "qc_approved"

ITEM_STATUS_READY = "ready"
ITEM_STATUS_DELIVERED = "delivered"
ITEM_STATUS_CANCELLED = "cancelled"


ORDER_STATUS_DRAFT = "draft"
ORDER_STATUS_AWAITING = "awaiting"
ORDER_STATUS_CONFIRMED = "confirmed"
ORDER_STATUS_MANUFACTURING = "manufacturing"
ORDER_STATUS_READY = "ready"
ORDER_STATUS_DELIVERED = "delivered"
ORDER_STATUS_CANCELLED = "cancelled"


SEND_TO_WORKSHOP = "workshop"
SEND_TO_MANUFACTURER = "manufacturer"


TERMINAL_ITEM_STATUSES = {
    ITEM_STATUS_DELIVERED,
    ITEM_STATUS_CANCELLED,
}

LOCKED_ORDER_STATUSES = {
    ORDER_STATUS_DRAFT,
    ORDER_STATUS_DELIVERED,
    ORDER_STATUS_CANCELLED,
}


WORKSHOP_ACTIVE_STATUSES = {
    ITEM_STATUS_WORKSHOP_QUEUE,
    ITEM_STATUS_MANUFACTURING,
    ITEM_STATUS_READY_FOR_FITTING,
    ITEM_STATUS_FITTING_COMPLETED,
    ITEM_STATUS_QC_PENDING,
    ITEM_STATUS_NEEDS_REVISION,
    ITEM_STATUS_QC_APPROVED,
    ITEM_STATUS_READY,
}


SUPPLIER_ACTIVE_STATUSES = {
    ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
    ITEM_STATUS_AWAITING_SUPPLIER,
    ITEM_STATUS_RECEIVED_FROM_SUPPLIER,
}

RELEASED_ITEM_STATUSES = (
    WORKSHOP_ACTIVE_STATUSES
    | SUPPLIER_ACTIVE_STATUSES
    | TERMINAL_ITEM_STATUSES
)

# اقلامی که هنوز به کارگاه/تولیدکننده ارسال نشده‌اند
PRE_RELEASE_ITEM_STATUSES = {
    ITEM_STATUS_DRAFT,
    ITEM_STATUS_PENDING,
}

# اقلام در جریان کارگاه (ارسال‌شده و هنوز تحویل/لغو نشده)
ACTIVE_ITEM_STATUSES = RELEASED_ITEM_STATUSES - TERMINAL_ITEM_STATUSES

# تغییر وضعیت‌هایی که بدون نوشتن دلیل مجاز نیستند
REASON_REQUIRED_STATUSES = {
    ITEM_STATUS_NEEDS_REVISION,
    ITEM_STATUS_CANCELLED,
}

# وضعیت‌هایی که اطلاعات تولیدکننده در آن‌ها قابل ویرایش است
SUPPLIER_INFO_EDITABLE_STATUSES = {
    ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
    ITEM_STATUS_AWAITING_SUPPLIER,
}

# مراحل صف کاری قلم‌محور: (کلید، عنوان، آیکون، وضعیت‌ها)
ITEM_STAGES = (
    ("queue", "در صف کارگاه", "fas fa-inbox", (
        ITEM_STATUS_WORKSHOP_QUEUE,
    )),
    ("supplier", "تولیدکننده", "fas fa-industry", (
        ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
        ITEM_STATUS_AWAITING_SUPPLIER,
        ITEM_STATUS_RECEIVED_FROM_SUPPLIER,
    )),
    ("manufacturing", "در حال ساخت", "fas fa-tools", (
        ITEM_STATUS_MANUFACTURING,
        ITEM_STATUS_NEEDS_REVISION,
    )),
    ("fitting", "پرو", "fas fa-shoe-prints", (
        ITEM_STATUS_READY_FOR_FITTING,
        ITEM_STATUS_FITTING_COMPLETED,
    )),
    ("qc", "کنترل کیفیت", "fas fa-clipboard-check", (
        ITEM_STATUS_QC_PENDING,
        ITEM_STATUS_QC_APPROVED,
    )),
    ("ready", "آماده تحویل", "fas fa-check-circle", (
        ITEM_STATUS_READY,
    )),
)

ITEM_STAGE_STATUSES = {key: statuses for key, _, _, statuses in ITEM_STAGES}

ITEM_STATUS_TRANSITIONS = {
    ITEM_STATUS_DRAFT: {
        ITEM_STATUS_PENDING,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_PENDING: {
        ITEM_STATUS_WORKSHOP_QUEUE,
        ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
        ITEM_STATUS_MANUFACTURING,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_WORKSHOP_QUEUE: {
        ITEM_STATUS_MANUFACTURING,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_MANUFACTURING: {
        ITEM_STATUS_READY_FOR_FITTING,
        ITEM_STATUS_QC_PENDING,
        ITEM_STATUS_READY,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION: {
        ITEM_STATUS_AWAITING_SUPPLIER,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_AWAITING_SUPPLIER: {
        ITEM_STATUS_RECEIVED_FROM_SUPPLIER,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_RECEIVED_FROM_SUPPLIER: {
        ITEM_STATUS_MANUFACTURING, 
        ITEM_STATUS_READY_FOR_FITTING,
        ITEM_STATUS_QC_PENDING,
        ITEM_STATUS_READY,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_READY_FOR_FITTING: {
        ITEM_STATUS_QC_PENDING,
        ITEM_STATUS_FITTING_COMPLETED,
        ITEM_STATUS_NEEDS_REVISION,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_FITTING_COMPLETED: {
        ITEM_STATUS_QC_PENDING,
        ITEM_STATUS_NEEDS_REVISION,
        ITEM_STATUS_READY,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_QC_PENDING: {
        ITEM_STATUS_QC_APPROVED,
        ITEM_STATUS_NEEDS_REVISION,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_NEEDS_REVISION: {
        ITEM_STATUS_MANUFACTURING,
        ITEM_STATUS_QC_PENDING,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_QC_APPROVED: {
        ITEM_STATUS_READY,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_READY: {
        ITEM_STATUS_DELIVERED,
        ITEM_STATUS_NEEDS_REVISION,
        ITEM_STATUS_CANCELLED,
    },
    ITEM_STATUS_DELIVERED: set(),
    ITEM_STATUS_CANCELLED: set(),
}


SYSTEM_TRANSITIONS = {
    ITEM_STATUS_PENDING: {
        ITEM_STATUS_WORKSHOP_QUEUE,
        ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
    },
}


# (tone, icon) برای نمایش یکدست وضعیت‌ها در همه قالب‌ها
ITEM_STATUS_UI = {
    ITEM_STATUS_DRAFT: ("secondary", "fas fa-pencil-alt"),
    ITEM_STATUS_PENDING: ("warning", "fas fa-hourglass-half"),
    ITEM_STATUS_WORKSHOP_QUEUE: ("primary", "fas fa-inbox"),
    ITEM_STATUS_MANUFACTURING: ("warning", "fas fa-tools"),
    ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION: ("secondary", "fas fa-file-signature"),
    ITEM_STATUS_AWAITING_SUPPLIER: ("info", "fas fa-industry"),
    ITEM_STATUS_RECEIVED_FROM_SUPPLIER: ("primary", "fas fa-box"),
    ITEM_STATUS_READY_FOR_FITTING: ("info", "fas fa-shoe-prints"),
    ITEM_STATUS_FITTING_COMPLETED: ("info", "fas fa-check"),
    ITEM_STATUS_QC_PENDING: ("purple", "fas fa-clipboard-check"),
    ITEM_STATUS_NEEDS_REVISION: ("danger", "fas fa-undo"),
    ITEM_STATUS_QC_APPROVED: ("success", "fas fa-check-double"),
    ITEM_STATUS_READY: ("success", "fas fa-check-circle"),
    ITEM_STATUS_DELIVERED: ("dark", "fas fa-box-open"),
    ITEM_STATUS_CANCELLED: ("danger", "fas fa-times-circle"),
}

ORDER_STATUS_UI = {
    ORDER_STATUS_DRAFT: ("secondary", "fas fa-pencil-alt"),
    ORDER_STATUS_AWAITING: ("warning", "fas fa-hourglass-half"),
    ORDER_STATUS_CONFIRMED: ("primary", "fas fa-clipboard-check"),
    ORDER_STATUS_MANUFACTURING: ("warning", "fas fa-tools"),
    ORDER_STATUS_READY: ("success", "fas fa-check-circle"),
    ORDER_STATUS_DELIVERED: ("dark", "fas fa-box-open"),
    ORDER_STATUS_CANCELLED: ("danger", "fas fa-times-circle"),
}

# وضعیت‌هایی که ویرایش اندازه‌ها و مشخصات در آن‌ها مجاز است
# (بعد از ارسال به کنترل کیفیت تا آماده‌تحویل فقط‌خواندنی است؛ از طریق «نیاز به اصلاح» باز می‌شود)
SPECS_LOCKED_AFTER_QC_STATUSES = {
    ITEM_STATUS_QC_PENDING,
    ITEM_STATUS_QC_APPROVED,
    ITEM_STATUS_READY,
}
SPECS_EDITABLE_STATUSES = ACTIVE_ITEM_STATUSES - SPECS_LOCKED_AFTER_QC_STATUSES