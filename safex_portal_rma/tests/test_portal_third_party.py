import re

from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestPortalThirdParty(HttpCase):
    """Dealer portal: an RMA of third-party (non-SafeX) devices, added without verification."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dealer = cls.env['res.partner'].create({'name': 'TP Test Dealer', 'is_company': True,
                                                    'is_safex_dealer': True})
        cls.portal_user = new_test_user(cls.env, login='tp_portal_dealer', password='tp_portal_dealer',
                                        groups='base.group_portal', name='TP Portal Contact')
        cls.portal_user.partner_id.parent_id = cls.dealer
        cls.brand = cls.env.ref('safex_rma_core.device_brand_zebra')

    def _form_page(self):
        response = self.url_open('/my/rma/new')
        self.assertEqual(response.status_code, 200)
        return response.text

    def _submit(self, **values):
        html = self._form_page()
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        data = {
            'csrf_token': token,
            'device_index': '0',
            'serial_0': 'zb-55 01',
            'imei_0': '',
            'third_party_0': '1',
            'tp_brand_id_0': str(self.brand.id),
            'tp_model_0': 'TC52',
            'complaint_0': 'Does not power on',
            'acc_battery_0': '1',
            'acc_battery_sno_0': 'ANY-BATTERY-1',
            'third_party_ack': '1',
        }
        data.update(values)
        data = {key: value for key, value in data.items() if value is not None}
        return self.url_open('/my/rma/new', data=data)

    def test_form_offers_brands(self):
        self.authenticate('tp_portal_dealer', 'tp_portal_dealer')
        html = self._form_page()
        self.assertIn('Add a third-party device', html)
        self.assertIn('>Zebra</option>', html)

    def test_third_party_rma_created(self):
        self.authenticate('tp_portal_dealer', 'tp_portal_dealer')
        response = self._submit()
        self.assertIn('message=created', response.url)
        rma = self.env['safex.rma'].search([('partner_id', '=', self.dealer.id)])
        self.assertEqual(len(rma), 1)
        line = rma.line_ids
        self.assertTrue(line.is_third_party)
        self.assertFalse(line.lot_id)
        self.assertEqual(line.tp_brand_id, self.brand)
        self.assertEqual(line.device_serial, 'zb-55 01')
        self.assertEqual(line.device_model, 'Zebra TC52 (Third-Party)')
        # Accessory serial recorded as given, without verification.
        self.assertEqual(line.acc_declared_battery_sno, 'ANY-BATTERY-1')
        self.assertTrue(rma.has_third_party)
        self.assertEqual(rma.state, 'submitted')
        # Third-party devices only: the company handling the dealer's RMAs (dealer's default company).
        expected = (self.dealer.company_id or self.portal_user.company_id)._get_safex_rma_company()
        self.assertEqual(rma.company_id, expected)
        detail = self.url_open(response.url).text
        self.assertIn('Zebra TC52 (Third-Party) - zb-55 01', detail)

    def test_chargeable_confirmation_required(self):
        self.authenticate('tp_portal_dealer', 'tp_portal_dealer')
        response = self._submit(third_party_ack=None)
        self.assertIn('third-party devices is chargeable', response.text)
        self.assertFalse(self.env['safex.rma'].search([('partner_id', '=', self.dealer.id)]))

    def test_missing_details_refused(self):
        self.authenticate('tp_portal_dealer', 'tp_portal_dealer')
        response = self._submit(tp_model_0='')
        self.assertIn('needs a brand, a model, a serial number', response.text)
        self.assertFalse(self.env['safex.rma'].search([('partner_id', '=', self.dealer.id)]))

    def test_same_serial_twice_refused(self):
        self.authenticate('tp_portal_dealer', 'tp_portal_dealer')
        response = self._submit(**{
            'device_index': ['0', '1'],
            'serial_1': 'ZB5501', 'third_party_1': '1', 'tp_brand_id_1': str(self.brand.id),
            'tp_model_1': 'TC52', 'complaint_1': 'Same device',
        })
        self.assertIn('A device can only be added once', response.text)
