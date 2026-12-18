"""Shared constants of the CRM.

Stored values are English (translated to German in the UI via translations/de.csv).
"""

PROSPECT = "SCM Interessent"
ACTIVITY = "SCM Aktivitaet"
CAPTURE = "SCM Erfassung"
TRADE_FAIR = "SCM Messe"
SETTINGS = "SCM CRM Settings"
CRM_ROLE = "CRM User"

# Doctypes that act as "organization" in the CRM.
ORG_DOCTYPES = (PROSPECT, "Customer", "Supplier")

STATUS_NEW = "New"
STATUS_IN_CONTACT = "In Contact"
STATUS_QUALIFIED = "Qualified"
STATUS_SAMPLE_OFFER = "Sample / Offer"
STATUS_ACTIVE = "Active"
STATUS_DORMANT = "Dormant"
STATUSES = (
	STATUS_NEW,
	STATUS_IN_CONTACT,
	STATUS_QUALIFIED,
	STATUS_SAMPLE_OFFER,
	STATUS_ACTIVE,
	STATUS_DORMANT,
)

ROLE_SALES = "Sales"
ROLE_PURCHASING = "Purchasing"

SOURCE_TRADE_FAIR = "Trade Fair"
SOURCES = (SOURCE_TRADE_FAIR, "Customer Visit", "Website", "Referral", "Other")

ACTIVITY_TYPES = ("Note", "Call", "Meeting", "Trade Fair Conversation", "E-Mail")
ACTIVITY_TRADE_FAIR = "Trade Fair Conversation"

# Field names of the common CRM fields per organization doctype.
ORG_FIELDS = {
	PROSPECT: {
		"title": "organization_name",
		"type": "org_type",
		"country": "country",
		"account_manager": "account_manager",
		"status": "status",
		"dormant_reason": "dormant_reason",
		"source": "source",
		"trade_fair": "trade_fair",
		"last_activity": "last_activity",
		"next_follow_up": "next_follow_up",
		"website": "website",
	},
	"Customer": {
		"title": "customer_name",
		"type": "customer_group",
		"country": "scm_country",
		"account_manager": "account_manager",  # ERPNext standard field, reused
		"status": "scm_status",
		"dormant_reason": "scm_dormant_reason",
		"source": "scm_source",
		"trade_fair": "scm_trade_fair",
		"last_activity": "scm_last_activity",
		"next_follow_up": "scm_next_follow_up",
		"website": "website",
	},
	"Supplier": {
		"title": "supplier_name",
		"type": "supplier_group",
		"country": "country",
		"account_manager": "scm_account_manager",
		"status": "scm_status",
		"dormant_reason": "scm_dormant_reason",
		"source": "scm_source",
		"trade_fair": "scm_trade_fair",
		"last_activity": "scm_last_activity",
		"next_follow_up": "scm_next_follow_up",
		"website": "website",
	},
}
