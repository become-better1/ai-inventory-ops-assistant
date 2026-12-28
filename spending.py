"""Currency-aware totals for active purchases and relevant inventory events."""


def summarize_spending(purchases, events):
    groups = {}
    unknown_currency = 0

    def add(currency, field, amount):
        nonlocal unknown_currency
        if currency is None:
            unknown_currency += 1
            return
        group = groups.setdefault(currency, {
            'purchases_minor': 0, 'deductions_minor': 0,
            'sale_income_minor': 0, 'unknown_amount_count': 0,
        })
        if amount is None:
            group['unknown_amount_count'] += 1
        else:
            group[field] += amount

    for row in purchases:
        add(row['currency'], 'purchases_minor', row['total_amount_minor'])
    for row in events:
        field = ('sale_income_minor' if row['event_type'] == 'sale_income_received'
                 else 'deductions_minor')
        add(row['currency'], field, row['amount_minor'])

    # An unknown currency could belong to any group, so none can be final.
    for group in groups.values():
        net = group['purchases_minor'] - group['deductions_minor'] - group['sale_income_minor']
        group['known_net_minor'] = net
        group['complete'] = not (group['unknown_amount_count'] or unknown_currency)
        group['net_minor'] = net if group['complete'] else None
    return {
        'by_currency': groups,
        'unknown_currency_count': unknown_currency,
        'complete': not unknown_currency and all(g['complete'] for g in groups.values()),
    }
