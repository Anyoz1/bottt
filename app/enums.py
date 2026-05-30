from enum import StrEnum


class UserRole(StrEnum):
    SUPPLIER = "supplier"
    CLIENT = "client"


class CompanyType(StrEnum):
    SUPPLIER = "supplier"
    CLIENT = "client"


class InvoiceStatus(StrEnum):
    NEW = "NEW"
    INVOICE_CREATED = "INVOICE_CREATED"
    SHIPPED = "SHIPPED"
    RECOGNIZED = "RECOGNIZED"
    CHECKING = "CHECKING"
    ACCEPTED = "ACCEPTED"
    DISCREPANCY_CREATED = "DISCREPANCY_CREATED"
    DISCREPANCY_APPROVED = "DISCREPANCY_APPROVED"
    DISCREPANCY_REJECTED = "DISCREPANCY_REJECTED"
    CLOSED = "CLOSED"


class AcceptanceStatus(StrEnum):
    NOT_CHECKED = "NOT_CHECKED"
    ACCEPTED = "ACCEPTED"
    SHORTAGE = "SHORTAGE"
    SUBSTITUTION = "SUBSTITUTION"
    DAMAGED = "DAMAGED"
    SURPLUS = "SURPLUS"


class DiscrepancyType(StrEnum):
    SHORTAGE = "SHORTAGE"
    SUBSTITUTION = "SUBSTITUTION"
    DAMAGED = "DAMAGED"
    SURPLUS = "SURPLUS"


class DiscrepancyActStatus(StrEnum):
    CREATED = "CREATED"
    SENT = "SENT"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
