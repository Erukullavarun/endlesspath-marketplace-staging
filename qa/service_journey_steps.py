"""Shared compiled-browser navigation for the new details → cart → checkout UI."""
from datetime import datetime,timedelta,timezone
from playwright.sync_api import expect
IST=timezone(timedelta(hours=5,minutes=30))

def prepare_checkout(dialog,slot=None,address=None,notes=None):
    expect(dialog.get_by_test_id('service-detail-step')).to_be_visible()
    expect(dialog.get_by_test_id('checkout-payment-options')).to_have_count(0)
    dialog.get_by_test_id('add-to-cart-btn').click()
    expect(dialog.get_by_test_id('service-cart-step')).to_be_visible()
    dialog.get_by_test_id('booking-date-input').fill(slot or (datetime.now(IST)+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'))
    if address is not None:dialog.get_by_test_id('booking-address-input').fill(address)
    if notes is not None:dialog.get_by_test_id('booking-notes-input').fill(notes)
    dialog.get_by_test_id('continue-checkout-btn').click()
    expect(dialog.get_by_test_id('service-checkout-step')).to_be_visible()
    return dialog
