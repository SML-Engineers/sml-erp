from django.urls import path

from . import views as v

urlpatterns = [
    path("voucher-types/", v.TypeListView.as_view(), name="voucher-type-list"),
    path("voucher-types/<int:pk>/", v.TypeDetailView.as_view(), name="voucher-type-detail"),
]

urlpatterns += [
    path("vouchers/", v.VoucherListView.as_view(), name="voucher-list"),
    path(
        "vouchers/transfer-accounts/",
        v.TransferAccountsView.as_view(),
        name="voucher-transfer-accounts",
    ),
    path(
        "vouchers/payee-balance/<int:payee_pk>/",
        v.PayeeBalanceView.as_view(),
        name="voucher-payee-balance",
    ),
    path("vouchers/waiting/", v.WaitingView.as_view(), name="voucher-waiting"),
    path("vouchers/dashboard/", v.DashboardView.as_view(), name="voucher-dashboard"),
    path("vouchers/deleted/", v.DeletedListView.as_view(), name="voucher-deleted"),
    path("vouchers/amendments/", v.AmendmentListView.as_view(), name="voucher-amendments"),
    path(
        "vouchers/reports/approved/",
        v.ApprovedReportView.as_view(),
        name="voucher-report-approved",
    ),
    path(
        "vouchers/reports/pending/",
        v.PendingReportView.as_view(),
        name="voucher-report-pending",
    ),
    path(
        "vouchers/cancellations/",
        v.CancellationListView.as_view(),
        name="voucher-cancellations",
    ),
    path(
        "vouchers/cancellations/<int:pk>/approve/",
        v.CancellationDecisionView.as_view(),
        {"decision": "approve"},
        name="voucher-cancellation-approve",
    ),
    path(
        "vouchers/cancellations/<int:pk>/reject/",
        v.CancellationDecisionView.as_view(),
        {"decision": "reject"},
        name="voucher-cancellation-reject",
    ),
    path("vouchers/decisions/", v.BulkDecisionView.as_view(), name="voucher-decisions"),
    path("vouchers/send/", v.SendManyView.as_view(), name="voucher-send-many"),
    path("vouchers/<int:pk>/", v.VoucherDetailView.as_view(), name="voucher-detail"),
    path("vouchers/<int:pk>/coding/", v.CodingView.as_view(), name="voucher-coding"),
    path(
        "vouchers/<int:pk>/approve/",
        v.DecisionView.as_view(),
        {"decision": "approve"},
        name="voucher-approve",
    ),
    path(
        "vouchers/<int:pk>/return/",
        v.DecisionView.as_view(),
        {"decision": "return"},
        name="voucher-return",
    ),
    path(
        "vouchers/<int:pk>/back-to-accountant/",
        v.DecisionView.as_view(),
        {"decision": "accountant"},
        name="voucher-back-to-accountant",
    ),
    path(
        "vouchers/<int:pk>/reject/",
        v.DecisionView.as_view(),
        {"decision": "reject"},
        name="voucher-reject",
    ),
    path("vouchers/<int:pk>/submit/", v.SubmitView.as_view(), name="voucher-submit"),
    path("vouchers/<int:pk>/print/", v.PrintView.as_view(), name="voucher-print"),
    path("vouchers/<int:pk>/amend/", v.AmendView.as_view(), name="voucher-amend"),
    path("vouchers/<int:pk>/history/", v.HistoryView.as_view(), name="voucher-history"),
    path("vouchers/<int:pk>/cancel/", v.CancelRequestView.as_view(), name="voucher-cancel"),
    path("vouchers/<int:pk>/delete/", v.DeleteView.as_view(), name="voucher-delete"),
    path("vouchers/<int:pk>/revise/", v.ReviseView.as_view(), name="voucher-revise"),
    path(
        "vouchers/<int:pk>/attachments/",
        v.AttachmentListView.as_view(),
        name="voucher-attachments",
    ),
    path(
        "vouchers/<int:pk>/attachments/<int:attachment_pk>/",
        v.AttachmentDetailView.as_view(),
        name="voucher-attachment",
    ),
]
