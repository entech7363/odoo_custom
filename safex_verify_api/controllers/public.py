import logging

from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import str2bool

_logger = logging.getLogger(__name__)

PARAM_PREFIX = 'safex_verify_api.public_'
DEFAULT_RATE_LIMIT = 10  # checks per minute and visitor IP
CAPTCHA_ACTION = 'safex_verify'
MAX_IDENTIFIER_LENGTH = 64
RETRY_AFTER = 60  # seconds


class SafexPublicVerify(http.Controller):
    """CR-02: public device verification page, linked from the SafeX website's button.

    GET  /safex/verify        the standalone page (own template, style and script: the portal is untouched)
    POST /safex/verify/check  serial_no + imei (+ csrf_token, recaptcha_token_response), answers JSON:
         {"status": "verified", "product": ..., "distributor": ...} | {"status": "not_found"}
         | {"status": "rate_limited"|"captcha"|"bad_request"|"disabled"}
    No login: protected by the per visitor limit, the CSRF token, the optional captcha and the call
    history (Repair > Configuration > Device Verification > Call History; the IMEI is never stored).
    """

    def _safex_public_config(self):
        ICP = request.env['ir.config_parameter'].sudo()
        try:
            rate_limit = int(ICP.get_param(PARAM_PREFIX + 'rate_limit') or DEFAULT_RATE_LIMIT)
        except ValueError:
            rate_limit = DEFAULT_RATE_LIMIT
        captcha = (str2bool(ICP.get_param(PARAM_PREFIX + 'captcha', 'False'), default=False)
                   and hasattr(request.env['ir.http'], '_verify_request_recaptcha_token'))
        return {
            'enabled': str2bool(ICP.get_param(PARAM_PREFIX + 'enabled', 'False'), default=False),
            'rate_limit': max(rate_limit, 1),
            'captcha_key': captcha and ICP.get_param('recaptcha_public_key') or False,
        }

    @http.route('/safex/verify', type='http', auth='public', methods=['GET'], sitemap=False)
    def safex_public_verify_page(self, **kw):
        config = self._safex_public_config()
        company = request.env.company.sudo()
        portal_installed = request.env['ir.module.module'].sudo().search_count(
            [('name', '=', 'safex_portal_rma'), ('state', '=', 'installed')]) > 0
        return request.render('safex_verify_api.public_verify_page', {
            'enabled': config['enabled'],
            'captcha_key': config['captcha_key'],
            'company': company,
            'help_html': company.safex_verify_help_html,
            'max_length': MAX_IDENTIFIER_LENGTH,
            'dealer_url': '/web/login?redirect=/my/rma/new' if portal_installed else '/web/login',
        }, headers={'X-Robots-Tag': 'noindex', 'Cache-Control': 'no-store'})

    @http.route('/safex/verify/check', type='http', auth='public', methods=['POST'], csrf=True,
                sitemap=False)
    def safex_public_verify_check(self, serial_no='', imei='', **kw):
        env = request.env(su=True)
        Log = env['safex.verify.api.log']
        remote_ip = request.httprequest.remote_addr or ''
        serial_no, imei = str(serial_no or '').strip(), str(imei or '').strip()
        log_vals = {'remote_ip': remote_ip, 'serial_no': serial_no[:MAX_IDENTIFIER_LENGTH]}

        def reply(status, result=None, **payload):
            if result:
                Log.create(dict(log_vals, result=result))
            headers = [('Cache-Control', 'no-store')]
            if status == 'rate_limited':
                headers.append(('Retry-After', str(RETRY_AFTER)))
            return request.make_json_response(dict(payload, status=status), headers=headers)

        config = self._safex_public_config()
        if not config['enabled']:
            return reply('disabled')
        if Log._count_recent([('remote_ip', '=', remote_ip)]) >= config['rate_limit']:
            return reply('rate_limited', 'rate_limited')
        if not serial_no or not imei or len(serial_no) > MAX_IDENTIFIER_LENGTH or len(imei) > MAX_IDENTIFIER_LENGTH:
            return reply('bad_request', 'bad_request')
        if config['captcha_key']:
            try:
                human = env['ir.http']._verify_request_recaptcha_token(CAPTCHA_ACTION)
            except (UserError, ValidationError) as e:
                _logger.warning("SafeX public verification: captcha check failed: %s", e)
                human = False
            if not human:
                return reply('captcha', 'captcha')

        result = env['stock.lot']._safex_public_verify(serial_no, imei)
        if not result:
            return reply('not_found', 'not_found')
        return reply('verified', 'verified', product=result['product'], distributor=result['distributor'])
