import unittest

from spending import summarize_spending


class SpendingTests(unittest.TestCase):
    def test_currencies_and_event_categories(self):
        result = summarize_spending(
            [dict(currency='CNY', total_amount_minor=1000),
             dict(currency='USD', total_amount_minor=0)],
            [dict(currency='CNY', event_type=kind, amount_minor=amount)
             for kind, amount in [('returned', 150), ('cancelled', 50),
                                  ('sale_income_received', 100)]])
        self.assertTrue(result['complete'])
        self.assertEqual(result['by_currency']['USD']['net_minor'], 0)
        self.assertEqual(result['by_currency']['CNY'], dict(
            purchases_minor=1000, deductions_minor=200, sale_income_minor=100,
            unknown_amount_count=0, known_net_minor=700, complete=True, net_minor=700))

    def test_missing_amount_affects_only_its_currency(self):
        result = summarize_spending(
            [dict(currency=c, total_amount_minor=500) for c in ('CNY', 'USD')],
            [dict(currency='CNY', event_type='returned', amount_minor=None)])
        self.assertFalse(result['complete'])
        self.assertEqual(result['by_currency']['USD']['net_minor'], 500)
        self.assertIsNone(result['by_currency']['CNY']['net_minor'])
        self.assertEqual(result['by_currency']['CNY']['unknown_amount_count'], 1)

    def test_unknown_currency_prevents_all_final_totals(self):
        result = summarize_spending(
            [dict(currency=c, total_amount_minor=500) for c in ('CNY', 'USD', None)], [])
        self.assertEqual(result['unknown_currency_count'], 1)
        self.assertFalse(result['complete'])
        self.assertEqual(set(result['by_currency']), {'CNY', 'USD'})
        for group in result['by_currency'].values():
            self.assertEqual(group['known_net_minor'], 500)
            self.assertIsNone(group['net_minor'])
            self.assertFalse(group['complete'])
