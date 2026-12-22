from django.urls import path

from . import views
from .views import (
    actions, item_queue, job_sheet, measurements, notes, reports, specs, supplier,materials
)
 

app_name = 'workshop'


urlpatterns = [
    path(
        '',
        views.workshop_dashboard,
        name='dashboard',
    ),
    path(
        'orders/',
        views.workshop_order_list,
        name='order-list',
    ),
    path(
        'orders/<int:order_id>/',
        views.workshop_order_detail,
        name='order-detail',
    ),

    path(
        'orders/<int:order_id>/notes/',
        views.update_workshop_notes,
        name='update-workshop-notes',
    ),

    # Workflow
    path(
        "items/<int:item_id>/send-to-workshop/",
        actions.send_to_workshop_queue,
        name="send_to_workshop_queue",
    ),
    path(
        "orders/<int:order_id>/send-to-workshop/",
        actions.send_order_to_workshop_queue,
        name="send_order_to_workshop_queue",
    ),
    path(
        "orders/<int:order_id>/send-to-supplier/",
        actions.send_order_to_supplier_registration,
        name="send_order_to_supplier_registration",
    ),
    path(
        "items/<int:item_id>/start-manufacturing/",
        actions.start_manufacturing,
        name="start_manufacturing",
    ),
    path(
        "items/<int:item_id>/register-supplier-order/",
        actions.register_supplier_order,
        name="register_supplier_order",
    ),
    path(
        "items/<int:item_id>/mark-sent-to-supplier/",
        actions.mark_sent_to_supplier,
        name="mark_sent_to_supplier",
    ),
    path(
        "items/<int:item_id>/received-from-supplier/",
        actions.mark_received_from_supplier,
        name="mark_received_from_supplier",
    ),
    path(
        "items/<int:item_id>/ready-for-fitting/",
        actions.mark_ready_for_fitting,
        name="mark_ready_for_fitting",
    ),
    path(
        "items/<int:item_id>/send-to-qc/",
        actions.send_to_qc,
        name="send_to_qc",
    ),
    path(
        "items/<int:item_id>/approve-qc/",
        actions.approve_qc,
        name="approve_qc",
    ),
    path(
        "items/<int:item_id>/mark-ready/",
        actions.mark_ready,
        name="mark_ready",
    ),
    path(
        "items/<int:item_id>/deliver/",
        actions.deliver_item,
        name="deliver_item",
    ),
    path(
        "items/<int:item_id>/resume-manufacturing/",
        actions.resume_manufacturing,
        name="resume_manufacturing",
    ),
    path("items/<int:item_id>/specs/",
         specs.update_item_specs, name="update_item_specs"),
    path("items/<int:item_id>/supplier/",
         supplier.update_item_supplier, name="update_item_supplier"),
    path("items/<int:item_id>/cancel/", actions.cancel_item, name="cancel_item"),
    path("items/<int:item_id>/job-sheet/",
         job_sheet.item_job_sheet, name="item_job_sheet"),
    # actions
    path(
        "items/<int:item_id>/notes/",
        notes.update_item_notes,
        name="update_item_notes",
    ),
    path('measurements/', measurements.measurement_list, name='measurement-list'),
    path('measurements/<int:order_id>/',
         measurements.measurement_detail, name='measurement-detail'),
    path('measurements/<int:order_id>/return/',
         measurements.return_measurement_view, name='measurement-return'),
    path('items/', item_queue.workshop_item_queue, name='item-queue'),
    path("orders/<int:order_id>/bulk-send-to-qc/",
         actions.bulk_send_to_qc, name="bulk_send_to_qc"),
    path("items/<int:item_id>/fitting-completed/",
         actions.mark_fitting_completed, name="mark_fitting_completed"),
    path("items/<int:item_id>/request-revision/",
         actions.request_revision, name="request_revision"),
    
    path('report/', reports.workshop_report, name='report'),
    
    # inventory
    path("items/<int:item_id>/materials/", materials.update_item_materials, name="update_item_materials"),
]
