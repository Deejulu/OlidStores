"""
Corrections for known-bad coordinates in the upstream LGA dataset.

The open dataset (xosasx/nigerian-local-government-areas) carries a number of
copy-paste errors: several LGAs share one coordinate, and a few are nowhere
near their state. That matters here because the whole pricing model is built
on distance from the base location - a wrong coordinate silently produces a
wrong price.

Two lists are kept deliberately:

COORDINATE_FIXES
    Corrected values. Applied when seeding and when measuring distance, so
    both the stored value and the distance maths use the corrected point.
    These are approximate town-head coordinates, good enough for distance
    banding, not survey grade.

KNOWN_IMPERFECT
    Places where the upstream coordinate is not trustworthy but a confident
    correction is not available either. These are skipped when zones are
    auto-assigned, so they keep their current hand-set zone instead of being
    silently moved by bad data. They are listed in the admin so the owner can
    fix them by hand.
"""

# (state, lga) -> (latitude, longitude)
COORDINATE_FIXES = {
    # Ughelli is in central Delta, ~50 km from Warri. Upstream has both halves
    # at 9.75N 8.72E, which is far northern Nigeria and produced a 570 km
    # distance - enough to push a Warri customer into an absurd price band.
    ('Delta', 'Ughelli North'): (5.5533, 6.1333),   # HQ: Ughelli
    ('Delta', 'Ughelli South'): (5.4167, 6.1333),   # HQ: Otu-Jeremi
    # Both halves shared one point; their headquarters are distinct towns.
    ('Delta', 'Ethiope East'): (5.6833, 6.0500),    # HQ: Isiokolo
    ('Delta', 'Ethiope West'): (5.5833, 5.9500),    # HQ: Oghara
    ('Delta', 'Isoko North'): (5.7500, 6.2500),    # HQ: Ozoro
    ('Delta', 'Isoko South'): (5.4500, 6.1500),    # HQ: Oleh
    # Upstream places Uvwie's centroid 41 km north of Warri, while Effurun -
    # Uvwie's own headquarters, per Wikipedia - is 3.4 km from a Warri South
    # shop. The error put Ekpan, Enerhen and every other Uvvie town into
    # Zone 2 when they are the shop's own neighbours. Effurun's published
    # coordinates are used as the headquarters point, following the convention
    # stated at the top of this file.
    ('Delta', 'Uvwie'): (5.5555, 5.7850),          # HQ: Effurun
    # Plotted in the Gulf of Guinea upstream.
    ('Lagos', 'Surulere'): (6.5061, 3.3667),
    ('Lagos', 'Ikeja'): (6.6018, 3.3515),
    ('Lagos', 'Yaba'): (6.5095, 3.3711),
    ('Lagos', 'Lekki'): (6.4474, 3.4735),
    ('Lagos', 'Apapa'): (6.4550, 3.3640),
    ('Lagos', 'Lagos Island'): (6.4541, 3.3946),
    ('Lagos', 'Victoria Island'): (6.4281, 3.4219),
    ('Lagos', 'Badagry'): (6.4167, 2.8833),
    ('Oyo', 'Surulere'): (7.3833, 3.9000),
}

# (state, lga) pairs whose upstream coordinate duplicates another LGA and is
# not corrected above. Excluded from automatic zone assignment.
KNOWN_IMPERFECT = {
    ('Imo', 'Ezinihitte Mbaise'),
    ('Imo', 'Ideato North'),
    ('Anambra', 'Ihiala'),
    ('Imo', 'Orsu'),
    ('Ebonyi', 'Ohaozara'),
    ('Ebonyi', 'Ohaukwu'),
    ('Lagos', 'Ibeju-Lekki'),
    ('Benue', 'Obi'),
    ('Nasarawa', 'Obi'),
    ('Ekiti', 'Ado-Ekiti'),
    ('Ekiti', 'Irepodun/Ifelodun'),
    ('Kano', 'Nasarawa'),
    ('Nasarawa', 'Nasarawa'),
    ('Kebbi', 'Danko-Wasagu'),
    ('Kebbi', 'Yauri'),
}


def is_imperfect(state, lga):
    return (state, lga) in KNOWN_IMPERFECT


def coordinates_for(state, lga, lat, lon):
    """Return the best coordinates available for an LGA."""
    fix = COORDINATE_FIXES.get((state, lga))
    if fix is not None:
        return fix
    return lat, lon
