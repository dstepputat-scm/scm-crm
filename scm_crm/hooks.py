app_name = "scm_crm"
app_title = "SCM CRM"
app_publisher = "Speed Care Mineral GmbH"
app_description = "Schlankes CRM für Speed Care Mineral: Kontakte, Verlauf, Messe-Schnellerfassung"
app_email = ""
app_license = "Proprietary"

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": "scm_crm",
		"logo": "/assets/scm_crm/images/icon-192.png",
		"title": "Kontakte",
		"route": "/kontakte",
		"has_permission": "scm_crm.api.access.has_app_permission",
	}
]

# Single-page app under /kontakte (Vue 3 + frappe-ui, built into public/frontend)
website_route_rules = [
	{"from_route": "/kontakte/<path:app_path>", "to_route": "kontakte"},
]

# Fixtures: identical on test and production.
# Permissions on standard doctypes are NOT exported as Custom DocPerm fixtures on purpose:
# a Custom DocPerm row replaces all standard permissions of that doctype. They are added
# idempotently in after_migrate instead (scm_crm.setup.install.ensure_permissions).
fixtures = [
	{"dt": "Role", "filters": [["name", "=", "CRM User"]]},
	{
		"dt": "Custom Field",
		"filters": [["dt", "in", ["Customer", "Supplier"]], ["fieldname", "like", "scm_%"]],
	},
]

after_install = "scm_crm.setup.install.after_install"
after_migrate = "scm_crm.setup.install.after_migrate"

doc_events = {
	"Customer": {"validate": "scm_crm.crm.status.on_customer_validate"},
	"Supplier": {"validate": "scm_crm.crm.status.on_supplier_validate"},
	"ToDo": {
		"on_update": "scm_crm.crm.timeline.on_todo_change",
		"on_trash": "scm_crm.crm.timeline.on_todo_change",
	},
}

scheduler_events = {
	"daily": ["scm_crm.crm.dormant.suggest_dormant"],
}
