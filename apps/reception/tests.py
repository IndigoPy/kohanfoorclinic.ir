from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from .models import OrderInvoice, OrderService, Patient, PriceChangeLog, Services, ServicesCategory

class PricingBreakdownTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='reception')
        self.patient = Patient.objects.create(case_number='T-1', first_name='Test', last_name='Patient', gender='male', phone='09120000000')
        category = ServicesCategory.objects.create(name='Test')
        self.service = Services.objects.create(category=category, name='Test service', unit_price=Decimal('100000'))

    def test_new_item_stores_breakdown_and_creation_log(self):
        order = OrderService.create_or_update_from_wizard({'patient': self.patient, 'created_by': self.user, 'items': [{'service_id': self.service.id, 'unit_price': '125000', 'discount': '5000'}]}, is_draft=False)
        item = order.items.get()
        self.assertEqual(item.pricing_breakdown['unit_price_at_order'], '125000')
        self.assertEqual(PriceChangeLog.objects.get(order_item=item).change_type, 'created')

    def test_price_edit_creates_audit_log(self):
        order = OrderService.create_or_update_from_wizard({'patient': self.patient, 'created_by': self.user, 'items': [{'service_id': self.service.id, 'unit_price': '100000', 'discount': '0'}]}, is_draft=False)
        item = order.items.get()
        OrderService.create_or_update_from_wizard({'patient': self.patient, 'created_by': self.user, 'order_id': order.id, 'items': [{'item_id': item.id, 'service_id': self.service.id, 'unit_price': '140000', 'discount': '10000'}]}, is_draft=False)
        log = PriceChangeLog.objects.filter(order_item=item).order_by('-created_at').first()
        self.assertEqual(log.change_type, 'price_and_discount_changed')
        self.assertEqual(log.old_unit_price, Decimal('100000'))
        self.assertEqual(log.new_unit_price, Decimal('140000'))

    def test_invoice_keeps_pricing_snapshot(self):
        order = OrderService.create_or_update_from_wizard({
            'patient': self.patient, 'created_by': self.user,
            'items': [{'service_id': self.service.id, 'unit_price': '125000', 'discount': '5000'}],
        }, is_draft=False)
        invoice, created = OrderInvoice.issue_for_order(order, self.user)
        self.assertTrue(created)
        self.assertEqual(invoice.pricing_snapshot['order_total'], '120000.00')
        self.assertEqual(invoice.pricing_snapshot['items'][0]['unit_price'], '125000')
        self.assertEqual(invoice.pricing_snapshot['items'][0]['discount'], '5000')
