import io
p = r'C:\Users\user\Documents\web proj\E-Stores\delivery\services.py'
src = io.open(p, encoding='utf-8').read()
start = src.index('def available_states(store=None):')
end = src.index('def lgas_for_state(')
new_func = (
    'def available_states(store=None):\n'
    '\t"""\n'
    '\tThe states the checkout dropdown offers: exactly what the owner ticked.\n'
    '\n'
    '\tThe tick-list on the Content Management page is the single source of truth:\n'
    '\ta state is on the checkout dropdown because the platform owner ticked it\n'
    '\tin DeliveryState, not because a shop happens to have coverage rows for\n'
    '\tit. A shop\'s own StoreDeliveryState rows govern where the vendor can\n'
    '\tdeliver *to*, but they do not cap the dropdown.\n'
    '\n'
    '\tA state that is on but cannot be priced says so at the next step, when the\n'
    '\tcustomer picks a place and no price comes back, rather than by not existing.\n'
    '\t"""\n'
    '\treturn sorted(active_state_names(store), key=lambda s: s.lower())\n'
    '\n\n'
)
io.open(p, 'w', encoding='utf-8').write(src[:start] + new_func + src[end:])
print('replaced')