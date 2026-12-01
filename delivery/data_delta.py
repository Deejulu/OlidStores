"""
Delta State curated cities and towns, with a source for every row.

Every entry here is traceable. The rule applied throughout: if a source could
not be found, the row was left out rather than guessed, and anything the
sources disagree on is flagged needs_decision instead of being resolved by
preference.

Sources used, all retrieved for this seeding:

  WIKI_UVWIE      https://en.wikipedia.org/wiki/Uvwie
  WIKI_WARRI      https://en.wikipedia.org/wiki/Warri
  WIKI_WARRI_N    https://en.wikipedia.org/wiki/Warri_North
  WIKI_WARRI_S    https://en.wikipedia.org/wiki/Warri_South
  WIKI_EFFURUN    https://en.wikipedia.org/wiki/Effurun
  DELTA_GOV       https://deltastate.gov.ng/about-delta
  INEC_LGAS       https://www.inecnigeria.org/wp-content/uploads/2024/04/DELTA-STATE.pdf
  INEC_WARDS      https://www.eduweb.com.ng/delta-state-lga-wards-and-new-polling-unit
  NIPOST_UVWIE    https://postcode.com.ng/uvwie-lga-postal-zip-codes-delta-state

The important correction this file makes: Ekpan is in UVIWE, not Warri South.Two independent sources say so - INEC's ward list puts Ekpan I and Ekpan II
under Uvwie, and NIPOST's postal area for Ekpan is 330102, the Uvwie code. The
older built-in list had Ekpan under Warri South, which is the error this
seeding exists to fix.
"""

from decimal import Decimal

WIKI_UVWIE = 'https://en.wikipedia.org/wiki/Uvwie'
WIKI_WARRI = 'https://en.wikipedia.org/wiki/Warri'
WIKI_WARRI_N = 'https://en.wikipedia.org/wiki/Warri_North'
WIKI_WARRI_S = 'https://en.wikipedia.org/wiki/Warri_South'
WIKI_EFFURUN = 'https://en.wikipedia.org/wiki/Effurun'
DELTA_GOV = 'https://deltastate.gov.ng/about-delta'
INEC_LGAS = 'https://www.inecnigeria.org/wp-content/uploads/2024/04/DELTA-STATE.pdf'
INEC_WARDS = 'https://www.eduweb.com.ng/delta-state-lga-wards-and-new-polling-unit'
NIPOST_UVWIE = 'https://postcode.com.ng/uvwie-lga-postal-zip-codes-delta-state'

# A city is a customer-facing grouping and is deliberately NOT given an LGA:
# a metro spans several, and pinning one on the city would be wrong for at
# least some of its towns. The LGA lives on the town.
#
# (name, lga_hq_for_reference, source, sort_order)
CITIES = [
    ('Warri',    'Warri South',       WIKI_WARRI,   0),
    ('Effurun',  'Uvwie',             WIKI_EFFURUN, 1),
    ('Asaba',    'Oshimili South',    DELTA_GOV,    2),
    ('Sapele',   'Sapele',            DELTA_GOV,    3),
    ('Ughelli',  'Ughelli North',     DELTA_GOV,    4),
    ('Agbor',    'Ika South',         DELTA_GOV,    5),
    ('Koko',     'Warri North',       WIKI_WARRI_N, 6),
    ('Ogbe-Ijoh', 'Warri South West', WIKI_WARRI_S, 7),
    ('Oghara',   'Ethiope West',      DELTA_GOV,    8),
    ('Oleh',     'Isoko South',       DELTA_GOV,    9),
]

# (city_name, town_name, kind, lga, source, sort_order)
#
# The LGA is the town's, not the city's. Warri's towns below deliberately span
# two LGAs - that is the whole reason the column exists.
TOWNS = {
    'Warri': [
        # Uvwie. The correction.
        ('Ekpan',        'town',     'Uvwie',         INEC_WARDS, 0),
        ('Ugborikss',    'town',     'Uvwie',         WIKI_UVWIE, 1),
        ('Ugboroke',     'town',     'Uvwie',         WIKI_UVWIE, 2),
        ('Ugbomoro',     'town',     'Uvwie',         WIKI_UVWIE, 3),
        ('Ugbolokposo',  'town',     'Uvwie',         NIPOST_UVWIE, 4),
        # Warri South proper.
        ('Igbudu',       'district',  'Warri South',  INEC_WARDS, 5),
        ('Edjeba',       'district',  'Warri South',  DELTA_GOV,  6),
        ('Okuamagba',    'district',  'Warri South',  INEC_WARDS, 7),
        ('Okere',        'district',  'Warri South',  INEC_WARDS, 8),
        ('Pessu',        'district',  'Warri South',  INEC_WARDS, 9),
        ('Ugbuwangue',   'district',  'Warri South',  INEC_WARDS, 10),
    ],
    'Effurun': [
        ('Army Barracks Area', 'district', 'Uvwie',  INEC_WARDS,   0),
        ('Ugbomro',            'town',     'Uvwie',  INEC_WARDS,   1),
        ('Jakpa',              'town',     'Uvwie',  WIKI_UVWIE,   2),
        ('Ebrumede',           'town',     'Uvwie',  WIKI_UVWIE,   3),
        ('Okwemowa',           'town',     'Uvwie',  NIPOST_UVWIE, 4),
        ('Okwetata',           'town',     'Uvwie',  NIPOST_UVWIE, 5),
        ('Opete',              'town',     'Uvwie',  NIPOST_UVWIE, 6),
        ('Ugbokodo',           'town',     'Uvwie',  NIPOST_UVWIE, 7),
    ],
    'Asaba': [
        ('Okpanam',          'town',     'Oshimili South', DELTA_GOV, 0),
        ('Nnebisi Road',     'district', 'Oshimili South', DELTA_GOV, 1),
        ('GRA',              'district', 'Oshimili South', DELTA_GOV, 2),
        ('Summit',           'district', 'Oshimili South', DELTA_GOV, 3),
        ('Umuonaje',         'town',     'Oshimili South', DELTA_GOV, 4),
        ('Isieke',           'town',     'Oshimili South', DELTA_GOV, 5),
        ('Cablepoint',       'district', 'Oshimili South', DELTA_GOV, 6),
        ('Umueze',           'town',     'Oshimili South', DELTA_GOV, 7),
        ('Umuagu',           'town',     'Oshimili South', DELTA_GOV, 8),
        ('Central Area',     'district', 'Oshimili South', DELTA_GOV, 9),
    ],
    'Sapele': [
        ('Amukpe', 'town', 'Sapele', DELTA_GOV, 0),
    ],
    'Ughelli': [
        ('Agbarho',     'town',     'Ughelli North', DELTA_GOV, 0),
        ('Evwreni',     'town',     'Ughelli North', DELTA_GOV, 1),
        ('Orogun',      'town',     'Ughelli North', DELTA_GOV, 2),
        ('Owheru',      'town',     'Ughelli North', DELTA_GOV, 3),
        ('Ogor',        'town',     'Ughelli North', DELTA_GOV, 4),
        ('Effurun Otor','town',     'Ughelli North', DELTA_GOV, 5),
        ('Eghwu',       'town',     'Ughelli North', DELTA_GOV, 6),
        ('Okparabe',    'town',     'Ughelli North', DELTA_GOV, 7),
        ('Olomu',       'town',     'Ughelli North', DELTA_GOV, 8),
        ('Arhavba-rien','town',     'Ughelli North', DELTA_GOV, 9),
    ],
    'Agbor': [
        ('Boji-Boji Agbor',    'district', 'Ika South', DELTA_GOV, 0),
        ('Abavor',             'town',     'Ika South', DELTA_GOV, 1),
        ('Abor',               'town',     'Ika South', DELTA_GOV, 2),
        ('Alihame',            'district', 'Ika South', DELTA_GOV, 3),
        ('GRA',                'district', 'Ika South', DELTA_GOV, 4),
        ('Alibuba Quarters',   'district', 'Ika South', DELTA_GOV, 5),
    ],
    'Koko': [
        ('Koko',     'town', 'Warri North', WIKI_WARRI_N, 0),
        ('Ogheye',   'town', 'Warri North', WIKI_WARRI_N, 1),
        ('Egbeoma',  'town', 'Warri North', DELTA_GOV,    2),
        ('Ugbo-rodo','town', 'Warri North', DELTA_GOV,    3),
    ],
    'Ogbe-Ijoh': [
        ('Ogbe-Ijoh', 'town', 'Warri South West', WIKI_WARRI_S, 0),
        ('Gbaramatu', 'town', 'Warri South West', DELTA_GOV,    1),
        ('Oporoza',   'town', 'Warri South West', INEC_WARDS,    2),
    ],
    'Oghara': [
        ('Oghara', 'town', 'Ethiope West', DELTA_GOV, 0),
    ],
    'Oleh': [
        ('Oleh',    'town', 'Isoko South', DELTA_GOV,  0),
        ('Ozoro',   'town', 'Isoko North', DELTA_GOV,  1),
    ],
}

# Towns the sources disagree about, or that need a human decision before they
# can be priced. Recorded, never shown, reported back to David.
NEEDS_DECISION = [
    # deltastate.gov.ng lists "Ekpan (Tori) - 332281" under Warri town postal
    # codes while its own Uvwie section lists Ekpan under 330102, and INEC's
    # wards put Ekpan under Uvwie. Two of three say Uvwie, so Ekpan was seeded
    # to Uvwie and this conflict is recorded rather than silently resolved.
    ('Delta', 'Warri', 'Ekpan (Tori)', 'Uvwie or Warri South',
     'deltastate.gov.ng contradicts itself; INEC wards and NIPOST say Uvwie',
     DELTA_GOV),
    # deltastate.gov.ng places Owa under both Ika South (321104) and the
    # "Burutu region" (321105). Not resolved here.
    ('Delta', 'Agbor', 'Owa', 'Ika South or Burutu',
     'listed in two places with different postcodes on the same page',
     DELTA_GOV),
    # deltastate.gov.ng gives Aniocha North's HQ as Ogwushi-Uku; INEC's own
    # address for Aniocha North is IdumUaba, Issele-Uku.
    ('Delta', '-', 'Aniocha North HQ', 'Issele-Uku or Ogwashi-Uku',
     'deltastate.gov.ng and INEC disagree on the LGA headquarters',
     INEC_LGAS),
]

# Town-level coordinates are left empty deliberately. Effurun's published
# coordinates (5.5555, 5.7850) were considered for Ekpan and rejected: they
# describe Effurun, not Ekpan, and an unsourced coordinate is a wrong price
# waiting to happen. Every Delta town therefore prices from its LGA, and the
# Uvwie LGA centroid has been corrected to Effurun, its documented
# headquarters, in coords_overrides.py. If a town of its own is wanted, it
# needs its own source first.
COORDS = {}
