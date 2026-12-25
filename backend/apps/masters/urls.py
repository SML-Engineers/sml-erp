from django.urls import path

from . import banking_views as bv
from . import contact_views as ct
from . import costing_views as co
from . import currency_views as cv
from . import customer_views as cu
from . import limit_views as lv
from . import roster_views as rv
from . import supplier_views as sv
from . import views

urlpatterns = [
    path("sections/", views.SectionPickerView.as_view(), name="section-picker"),
    path("machines/", views.MachinePickerView.as_view(), name="machine-picker"),
    path("settings/sections/", views.SectionListView.as_view(), name="settings-section-list"),
    path(
        "settings/sections/<int:pk>/",
        views.SectionDetailView.as_view(),
        name="settings-section-detail",
    ),
    path("settings/machines/", views.MachineListView.as_view(), name="settings-machine-list"),
    path(
        "settings/machines/<int:pk>/",
        views.MachineDetailView.as_view(),
        name="settings-machine-detail",
    ),
    path(
        "settings/machines/<int:pk>/rates/",
        views.MachineRatesView.as_view(),
        name="settings-machine-rates",
    ),
    path(
        "settings/machines/<int:pk>/rates/<int:rate_pk>/",
        views.MachineRateDetailView.as_view(),
        name="settings-machine-rate-detail",
    ),
    path(
        "settings/machines/<int:pk>/photo/",
        views.MachinePhotoView.as_view(),
        name="settings-machine-photo",
    ),
    path("settings/factory/export/", views.FactoryExportView.as_view(), name="factory-export"),
    path("settings/factory/import/", views.FactoryImportView.as_view(), name="factory-import"),
    path("settings/shifts/", rv.ShiftListView.as_view(), name="settings-shift-list"),
    path("settings/shifts/<int:pk>/", rv.ShiftDetailView.as_view(), name="settings-shift-detail"),
    path("settings/roster-patterns/", rv.PatternListView.as_view(), name="roster-pattern-list"),
    path(
        "settings/roster-patterns/<int:pk>/",
        rv.PatternDetailView.as_view(),
        name="roster-pattern-detail",
    ),
    path("settings/crews/", rv.CrewListView.as_view(), name="crew-list"),
    path("settings/crews/<int:pk>/", rv.CrewDetailView.as_view(), name="crew-detail"),
    path("settings/rosters/", rv.AssignmentListView.as_view(), name="roster-list"),
    path("settings/rosters/preview/", rv.RosterPreviewView.as_view(), name="roster-preview"),
    path("settings/rosters/<int:pk>/", rv.AssignmentDetailView.as_view(), name="roster-detail"),
    path("currencies/", cv.CurrencyPickerView.as_view(), name="currency-picker"),
    path("exchange-rates/lookup/", cv.RateLookupView.as_view(), name="rate-lookup"),
    path("settings/currencies/", cv.CurrencyListView.as_view(), name="currency-list"),
    path(
        "settings/currencies/<str:code>/", cv.CurrencyDetailView.as_view(), name="currency-detail"
    ),
    path("settings/exchange-rates/", cv.RateListView.as_view(), name="rate-list"),
    path("settings/exchange-rates/import/", cv.RateImportView.as_view(), name="rate-import"),
    path("settings/exchange-rates/<int:pk>/", cv.RateDetailView.as_view(), name="rate-detail"),
    path("settings/quotation-limits/", lv.LimitListView.as_view(), name="limit-list"),
    path(
        "settings/quotation-limits/<int:pk>/confirm/",
        lv.LimitConfirmView.as_view(),
        name="limit-confirm",
    ),
    path(
        "settings/quotation-limits/<int:pk>/reject/",
        lv.LimitRejectView.as_view(),
        name="limit-reject",
    ),
    path(
        "settings/quotation-limits/<int:pk>/withdraw/",
        lv.LimitWithdrawView.as_view(),
        name="limit-withdraw",
    ),
    path("payees/", sv.SupplierListView.as_view(), name="payee-list"),
    path("payees/contacts/", ct.SupplierContactsView.as_view(), name="payee-contacts"),
    path("customers/contacts/", ct.CustomerContactsView.as_view(), name="customer-contacts"),
    path("payees/<int:pk>/", sv.SupplierDetailView.as_view(), name="payee-detail"),
    path(
        "payees/<int:pk>/bank-accounts/",
        sv.BankAccountListView.as_view(),
        name="payee-bank-accounts",
    ),
    path(
        "payees/<int:pk>/bank-accounts/<int:account_pk>/",
        sv.BankAccountDetailView.as_view(),
        name="payee-bank-account-detail",
    ),
    path(
        "payees/<int:pk>/acknowledge-bank-change/",
        sv.AcknowledgeBankChangeView.as_view(),
        name="payee-acknowledge-bank-change",
    ),
    path("costing/materials/", co.MaterialListView.as_view(), name="material-list"),
    path("costing/materials/<int:pk>/", co.MaterialDetailView.as_view(), name="material-detail"),
    path(
        "costing/materials/<int:pk>/rates/", co.MaterialRatesView.as_view(), name="material-rates"
    ),
    path(
        "costing/materials/<int:pk>/rates/<int:rate_pk>/",
        co.MaterialRateDetailView.as_view(),
        name="material-rate-detail",
    ),
    path("costing/labour-roles/", co.LabourRoleListView.as_view(), name="labour-role-list"),
    path(
        "costing/labour-roles/<int:pk>/",
        co.LabourRoleDetailView.as_view(),
        name="labour-role-detail",
    ),
    path(
        "costing/labour-roles/<int:pk>/rates/",
        co.LabourRatesView.as_view(),
        name="labour-role-rates",
    ),
    path(
        "costing/labour-roles/<int:pk>/rates/<int:rate_pk>/",
        co.LabourRateDetailView.as_view(),
        name="labour-rate-detail",
    ),
    path("costing/division-rates/", co.CostingRateListView.as_view(), name="costing-rate-list"),
    path(
        "costing/division-rates/<int:pk>/",
        co.CostingRateDetailView.as_view(),
        name="costing-rate-detail",
    ),
    path("customers/", cu.CustomerListView.as_view(), name="customer-list"),
    path("customers/export/", cu.CustomerExportView.as_view(), name="customer-export"),
    path("customers/import/", cu.CustomerImportView.as_view(), name="customer-import"),
    path("customers/<int:pk>/", cu.CustomerDetailView.as_view(), name="customer-detail"),
    path("customers/<int:pk>/active/", cu.CustomerActiveView.as_view(), name="customer-active"),
    path(
        "customers/<int:pk>/credit-terms/",
        cu.CustomerCreditTermsView.as_view(),
        name="customer-credit-terms",
    ),
    path("customers/<int:pk>/contacts/", cu.ContactListView.as_view(), name="customer-contacts"),
    path(
        "customers/<int:pk>/contacts/<int:contact_pk>/",
        cu.ContactDetailView.as_view(),
        name="customer-contact-detail",
    ),
    path("company-accounts/", bv.AccountListView.as_view(), name="company-account-list"),
    path(
        "company-accounts/<int:pk>/", bv.AccountDetailView.as_view(), name="company-account-detail"
    ),
    path(
        "company-accounts/<int:pk>/cheque-books/",
        bv.ChequeBookListView.as_view(),
        name="cheque-book-list",
    ),
    path(
        "company-accounts/<int:pk>/cheque-books/<int:book_pk>/close/",
        bv.ChequeBookCloseView.as_view(),
        name="cheque-book-close",
    ),
    path(
        "company-accounts/<int:pk>/cheques/",
        bv.ChequeRegisterView.as_view(),
        name="cheque-register",
    ),
    path(
        "company-accounts/ledgers/",
        bv.LedgerChoiceView.as_view(),
        name="company-account-ledgers",
    ),
    path(
        "company-accounts/custodians/",
        bv.CustodianListView.as_view(),
        name="company-account-custodians",
    ),
    path(
        "company-accounts/division-defaults/",
        bv.DivisionDefaultsView.as_view(),
        name="division-bank-defaults",
    ),
    path("users/<int:pk>/sections/", views.UserSectionsView.as_view(), name="user-sections"),
]
