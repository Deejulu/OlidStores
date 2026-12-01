"""
Curated list of well-known cities, towns and areas per state.

Deliberately NOT an exhaustive town database. Each state gets its capital plus
the major commercial places customers actually recognise.

Two ideas make the list usable rather than a flat wall of names:

* `kind` distinguishes a city from a town, a district, or a small area, so the
  checkout dropdown can label them honestly.
* `parent` records that one place sits INSIDE another. Ekpan is a district of
  Warri, not a separate destination - listing them side by side would let a
  customer pick either for the same address and would double the list for no
  reason. Sub-areas are shown indented under their parent city.

Zone codes: zone1 Ekpan/Warri, zone2 Warri metro, zone3 rest of Delta,
zone4 neighbouring states, zone5 rest of Nigeria. Every zone is set for a
state here so the list is correct the moment the owner switches that state on,
but the STATE toggle is what actually decides whether a state appears at
checkout - a place in a switched-off state is never offered.
"""

CITY = 'city'
TOWN = 'town'
DISTRICT = 'district'
AREA = 'area'

# State -> [(name, kind, parent_name_or_None, zone_code, lga_or_None)]
#
# `lga` is filled in only where we are certain. Where it is None the seeder
# falls back to matching the place name against the LGA list, and if that also
# fails the place simply has no LGA link - which is safe, because an unlinked
# place is still selectable on its own and simply cannot constrain the
# customer's LGA choice. A wrong link would be worse.
PLACES = {
    'Delta': [
        # Warri and its areas. Ekpan is inside Warri, not a sibling of it.
        ('Warri', CITY, None, 'zone1', 'Warri South'),
        ('Ekpan', DISTRICT, 'Warri', 'zone1', 'Warri South'),
        ('Alao', AREA, 'Warri', 'zone1', 'Warri South'),
        ('Okere', AREA, 'Warri', 'zone1', 'Warri South'),
        # Uvwie / Effurun
        ('Effurun', CITY, None, 'zone2', 'Uvwie'),
        # Okpe
        ('Okpe', TOWN, None, 'zone2', 'Okpe'),
        ('Forcados', TOWN, 'Okpe', 'zone2', 'Okpe'),
        # Burutu
        ('Burutu', TOWN, None, 'zone2', 'Burutu'),
        # Warri South West
        ('Ogbe-Ijoh', TOWN, None, 'zone2', 'Warri South West'),
        # Warri North
        ('Koko', TOWN, None, 'zone2', 'Warri North'),
        # Ethiope
        ('Oghara', TOWN, None, 'zone3', 'Ethiope West'),
        ('Isiokolo', TOWN, None, 'zone3', 'Ethiope East'),
        # Isoko
        ('Ozoro', TOWN, None, 'zone3', 'Isoko North'),
        ('Oleh', TOWN, None, 'zone3', 'Isoko South'),
        # Sapele
        ('Sapele', TOWN, None, 'zone3', 'Sapele'),
        ('Okuwai', TOWN, 'Sapele', 'zone3', 'Sapele'),
        # Asaba
        ('Asaba', CITY, None, 'zone3', 'Oshimili South'),
        ('Okpanam', TOWN, 'Asaba', 'zone3', 'Oshimili South'),
        # Ughelli
        ('Ughelli', TOWN, None, 'zone3', 'Ughelli North'),
        ('Otu-Jeremi', TOWN, None, 'zone3', 'Ughelli South'),
        ('Agbarha', TOWN, 'Otu-Jeremi', 'zone3', 'Ughelli South'),
        # Ika South / Agbor
        ('Agbor', TOWN, None, 'zone3', 'Ika South'),
        ('Igbanke', TOWN, 'Agbor', 'zone3', 'Ika South'),
        # Ndokwa
        ('Aboh', TOWN, None, 'zone3', 'Ndokwa East'),
        ('Kwale', TOWN, None, 'zone3', 'Ndokwa West'),
        # Oshimili North
        ('Agbarha-Otor', TOWN, None, 'zone3', 'Oshimili North'),
        # Aniocha
        ('Onitsha', CITY, None, 'zone3', 'Aniocha North'),
        # Bomadi / Patani
        ('Bomadi', TOWN, None, 'zone3', 'Bomadi'),
        ('Patani', TOWN, None, 'zone3', 'Patani'),
    ],
    'Lagos': [
        ('Lagos Island', CITY, None, 'zone5', 'Lagos Island'),
        ('Victoria Island', DISTRICT, 'Lagos Island', 'zone5', 'Lagos Island'),
        ('Ikeja', CITY, None, 'zone5', 'Ikeja'),
        ('Yaba', TOWN, 'Ikeja', 'zone5', 'Lagos Mainland'),
        ('Lekki', CITY, None, 'zone5', 'Eti-Osa'),
        ('Surulere', TOWN, None, 'zone5', 'Surulere'),
        ('Apapa', TOWN, None, 'zone5', 'Apapa'),
        ('Agege', TOWN, None, 'zone5', 'Agege'),
        ('Oshodi', TOWN, None, 'zone5', 'Oshodi-Isolo'),
        ('Ikorodu', TOWN, None, 'zone5', 'Ikorodu'),
        ('Epe', TOWN, None, 'zone5', 'Epe'),
        ('Badagry', TOWN, None, 'zone5', 'Badagry'),
    ],
    'Oyo': [
        ('Ibadan', CITY, None, 'zone5', None),
        ('Ogbomosho', CITY, None, 'zone5', None),
        ('Oyo', TOWN, None, 'zone5', None),
        ('Iseyin', TOWN, None, 'zone5', 'Iseyin'),
        ('Saki', TOWN, None, 'zone5', None),
        ('Igboho', TOWN, None, 'zone5', 'Ibarapa North'),
        ('Igbaju', TOWN, None, 'zone5', None),
        ('Eruwa', TOWN, None, 'zone5', None),
        ('Ago-Are', AREA, 'Ogbomosho', 'zone5', None),
    ],
    'Edo': [
        ('Benin City', CITY, None, 'zone4', 'Oredo'),
        ('Okada', TOWN, None, 'zone4', 'Oredo'),
        ('Auchi', TOWN, None, 'zone4', 'Akoko Edo'),
        ('Ekpoma', TOWN, None, 'zone4', 'Etsako West'),
        ('Uromi', TOWN, None, 'zone4', 'Orhionmwon'),
        ('Ubia', TOWN, None, 'zone4', 'Owan East'),
        ('Etsako', TOWN, None, 'zone4', 'Etsako Central'),
        ('Igueben', TOWN, None, 'zone4', None),
        ('Emadion', TOWN, None, 'zone4', None),
    ],
    'Rivers': [
        ('Port Harcourt', CITY, None, 'zone4', 'Port Harcourt'),
        ('Bonny', TOWN, None, 'zone4', 'Bonny'),
        ('Okrika', TOWN, None, 'zone4', 'Okrika'),
        ('Omoku', TOWN, None, 'zone4', 'Ogba/Egbema/Ndoni'),
        ('Eleme', TOWN, None, 'zone4', 'Eleme'),
        ('Degema', TOWN, None, 'zone4', 'Degema'),
        ('Ahoada', TOWN, None, 'zone4', 'Ahoada East'),
        ('Elele', AREA, 'Port Harcourt', 'zone4', 'Obio/Akpor'),
    ],
    'Anambra': [
        ('Onitsha', CITY, None, 'zone5', 'Onitsha North'),
        ('Awka', CITY, None, 'zone5', 'Awka South'),
        ('Nnewi', CITY, None, 'zone5', 'Nnewi South'),
        ('Ekwulobia', TOWN, None, 'zone5', 'Orumba South'),
        ('Ogbaru', TOWN, None, 'zone5', 'Ogbaru'),
        ('Ado', TOWN, None, 'zone5', 'Anaocha'),
        ('Nri', TOWN, None, 'zone5', 'Anaocha'),
        ('Obe', TOWN, None, 'zone5', 'Oyi'),
    ],
    'Imo': [
        ('Owerri', CITY, None, 'zone5', 'Owerri Municipal'),
        ('Orlu', TOWN, None, 'zone5', 'Orlu'),
        ('Okigwe', TOWN, None, 'zone5', 'Okigwe'),
        ('Mbaise', TOWN, None, 'zone5', 'Aboh Mbaise'),
        ('Aboh', TOWN, None, 'zone5', 'Aboh Mbaise'),
        ('Uratta', TOWN, None, 'zone5', 'Njaba'),
        ('Oguta', TOWN, None, 'zone5', 'Oguta'),
        ('Ezinihitte', TOWN, None, 'zone5', 'Ezinihitte Mbaise'),
    ],
    'Abia': [
        ('Aba', CITY, None, 'zone5', None),
        ('Umuahia', CITY, None, 'zone5', None),
        ('Ohafia', TOWN, None, 'zone5', 'Ohafia'),
        ('Arochukwu', TOWN, None, 'zone5', 'Arochukwu'),
        ('Bende', TOWN, None, 'zone5', 'Bende'),
        ('Isiala Ngwa', TOWN, None, 'zone5', None),
        ('Aba North', AREA, 'Aba', 'zone5', None),
    ],
    'Akwa Ibom': [
        ('Uyo', CITY, None, 'zone5', 'Uyo'),
        ('Eket', TOWN, None, 'zone5', 'Eket'),
        ('Ikot Ekpene', TOWN, None, 'zone5', 'Ikot Ekpene'),
        ('Ikot Abasi', TOWN, None, 'zone5', 'Ikot Abasi'),
        ('Oron', TOWN, None, 'zone5', 'Oron'),
        ('Abak', TOWN, None, 'zone5', 'Abak'),
        ('Ukanafun', TOWN, None, 'zone5', 'Ukanafun'),
        ('Ikot Use', TOWN, 'Ikot Abasi', 'zone5', 'Ikot Abasi'),
    ],
    'Cross River': [
        ('Calabar', CITY, None, 'zone5', 'Calabar Municipal'),
        ('Ugep', TOWN, None, 'zone5', 'Yakurr'),
        ('Ikom', TOWN, None, 'zone5', 'Ikom'),
        ('Ogoja', TOWN, None, 'zone5', 'Ogoja'),
        ('Obudu', TOWN, None, 'zone5', 'Obudu'),
        ('Udu', TOWN, None, 'zone5', 'Akamkpa'),
        ('Mkar', TOWN, None, 'zone5', 'Bekwarra'),
    ],
    'Enugu': [
        ('Enugu', CITY, None, 'zone5', None),
        ('Nsukka', TOWN, None, 'zone5', 'Nsukka'),
        ('Awgu', TOWN, None, 'zone5', 'Awgu'),
        ('Oji River', TOWN, None, 'zone5', 'Oji-River'),
        ('Udi', TOWN, None, 'zone5', 'Udi'),
        ('Nkanu', TOWN, None, 'zone5', None),
        ('Nike Lake', AREA, 'Enugu', 'zone5', None),
    ],
    'Benue': [
        ('Makurdi', CITY, None, 'zone5', 'Makurdi'),
        ('Otukpo', TOWN, None, 'zone5', 'Otukpo'),
        ('Gboko', TOWN, None, 'zone5', 'Gboko'),
        ('Katsina-Ala', TOWN, None, 'zone5', 'Katsina Ala'),
        ('Gbajdamber', TOWN, None, 'zone5', 'Tarka'),
        ('Oju', TOWN, None, 'zone5', 'Oju'),
    ],
    'Kaduna': [
        ('Kaduna', CITY, None, 'zone5', 'Kaduna North'),
        ('Zaria', CITY, None, 'zone5', 'Zaria'),
        ('Kafanchan', TOWN, None, 'zone5', None),
        ('Kachia', TOWN, None, 'zone5', 'Kachia'),
        ('Soba', TOWN, None, 'zone5', 'Soba'),
        ('Kaura Namoda', TOWN, None, 'zone5', None),
        ('Murtala Square', AREA, 'Kaduna', 'zone5', 'Kaduna North'),
    ],
    'Kano': [
        ('Kano', CITY, None, 'zone5', 'Kano Municipal'),
        ('Wudil', TOWN, None, 'zone5', 'Wudil'),
        ('Gaya', TOWN, None, 'zone5', 'Gaya'),
        ('Bichi', TOWN, None, 'zone5', 'Bichi'),
        ('Kumbotso', TOWN, None, 'zone5', 'kumbotso'),
        ('Dawudu', TOWN, None, 'zone5', None),
        ('Kano City Centre', AREA, 'Kano', 'zone5', 'Kano Municipal'),
    ],
    'Niger': [
        ('Minna', CITY, None, 'zone5', 'Chanchaga'),
        ('Bida', CITY, None, 'zone5', 'Bida'),
        ('Suleja', TOWN, None, 'zone5', 'Suleja'),
        ('Kuta', TOWN, None, 'zone5', 'Gurara'),
        ('Kontagora', TOWN, None, 'zone5', 'Kontagora'),
    ],
    'Kwara': [
        ('Ilorin', CITY, None, 'zone5', None),
        ('Offa', TOWN, None, 'zone5', 'Offa'),
        ('Jebba', TOWN, None, 'zone5', 'Kaiama'),
        ('Mokwa', TOWN, None, 'zone5', 'Mokwa'),
        ('Patashi', TOWN, None, 'zone5', None),
        ('Omu-Aran', TOWN, None, 'zone5', 'Moro'),
    ],
    'Ogun': [
        ('Abeokuta', CITY, None, 'zone5', None),
        ('Ijebu Ode', TOWN, None, 'zone5', 'Ijebu Ode'),
        ('Sagamu', TOWN, None, 'zone5', 'Shagamu'),
        ('Ota', TOWN, None, 'zone5', 'Ado-Odo/Ota'),
        ('Ilaro', TOWN, None, 'zone5', 'Yewa South'),
        ('Ago-Iwoye', TOWN, None, 'zone5', 'Ijebu North East'),
        ('Ijebu-Ogbe', AREA, 'Ijebu Ode', 'zone5', 'Ijebu Ode'),
    ],
    'Ondo': [
        ('Akure', CITY, None, 'zone4', 'Akure South'),
        ('Ondo', TOWN, None, 'zone4', 'Ondo West'),
        ('Owo', TOWN, None, 'zone4', 'Owo'),
        ('Akoko', TOWN, None, 'zone4', None),
        ('Oke-Araba', TOWN, None, 'zone4', None),
        ('Ila Orangun', TOWN, None, 'zone4', None),
    ],
    'Osun': [
        ('Osogbo', CITY, None, 'zone5', 'Osogbo'),
        ('Ile-Ife', TOWN, None, 'zone5', 'Ife Central'),
        ('Ilesa', TOWN, None, 'zone5', 'Ilesa West'),
        ('Ila Orangun', TOWN, None, 'zone5', 'Ila'),
        ('Irewole', TOWN, None, 'zone5', 'Irewole'),
        ('Iwo', TOWN, None, 'zone5', None),
    ],
    'Ekiti': [
        ('Ado-Ekiti', CITY, None, 'zone5', 'Ado-Ekiti'),
        ('Ikere-Ekiti', TOWN, None, 'zone5', 'Ikere'),
        ('Ise', TOWN, None, 'zone5', 'Ise/Orun'),
        ('Oye', TOWN, None, 'zone5', 'Oye'),
        ('Emure', TOWN, None, 'zone5', 'Emure'),
    ],
    'Ebonyi': [
        ('Abakaliki', CITY, None, 'zone5', 'Abakaliki'),
        ('Onuoha', TOWN, None, 'zone5', 'Ivo'),
        ('Emene', TOWN, None, 'zone5', None),
        ('Awo', TOWN, None, 'zone5', None),
        ('Otuakha', TOWN, None, 'zone5', None),
    ],
    'Bayelsa': [
        ('Yenagoa', CITY, None, 'zone5', 'Yenagoa'),
        ('Brass', TOWN, None, 'zone5', 'Brass'),
        ('Ogbia', TOWN, None, 'zone5', 'Ogbia'),
        ('Sagbama', TOWN, None, 'zone5', 'Sagbama'),
        ('Ekeremor', TOWN, None, 'zone5', 'Ekeremor'),
        ('Nembe', TOWN, None, 'zone5', 'Nembe'),
    ],
    'Plateau': [
        ('Jos', CITY, None, 'zone5', None),
        ('Pankshin', TOWN, None, 'zone5', 'Pankshin'),
        ('Shendam', TOWN, None, 'zone5', 'Shendam'),
        ('Mangu', TOWN, None, 'zone5', 'Mangu'),
        ('Barkin Ladi', TOWN, None, 'zone5', 'Barkin Ladi'),
    ],
    'Adamawa': [
        ('Yola', CITY, None, 'zone5', None),
        ('Mubi', TOWN, None, 'zone5', None),
        ('Numan', TOWN, None, 'zone5', 'Numan'),
        ('Gombe', TOWN, None, 'zone5', 'Gombe'),
        ('Hong', TOWN, None, 'zone5', 'Hong'),
        ('Michika', TOWN, None, 'zone5', 'Michika'),
    ],
    'Borno': [
        ('Maiduguri', CITY, None, 'zone5', 'Maiduguri'),
        ('Biu', TOWN, None, 'zone5', 'Biu'),
        ('Bama', TOWN, None, 'zone5', 'Bama'),
        ('Monguno', TOWN, None, 'zone5', 'Monguno'),
        ('Kukawa', TOWN, None, 'zone5', 'Kukawa'),
        ('Kaga', TOWN, None, 'zone5', 'Kaga'),
    ],
    'Bauchi': [
        ('Bauchi', CITY, None, 'zone5', 'Bauchi'),
        ('Azare', TOWN, None, 'zone5', 'Katagum'),
        ('Misau', TOWN, None, 'zone5', 'Misau'),
        ("Jama'are", TOWN, None, 'zone5', "Jama'are"),
        ('Katagum', TOWN, None, 'zone5', 'Katagum'),
        ('Kirfi', TOWN, None, 'zone5', 'Kirfi'),
        ('Wunti', AREA, 'Bauchi', 'zone5', None),
    ],
    'Kogi': [
        ('Lokoja', CITY, None, 'zone5', 'Lokoja'),
        ('Okene', TOWN, None, 'zone5', 'Okene'),
        ('Idah', TOWN, None, 'zone5', 'Idah'),
        ('Kabba', TOWN, None, 'zone5', 'Kabba/Bunu'),
        ('Ajaokuta', TOWN, None, 'zone5', 'Ajaokuta'),
    ],
    'Gombe': [
        ('Gombe', CITY, None, 'zone5', 'Gombe'),
        ('Dukku', TOWN, None, 'zone5', 'Dukku'),
        ('Kaltungo', TOWN, None, 'zone5', 'Kaltungo'),
        ('Billiri', TOWN, None, 'zone5', 'Billiri'),
    ],
    'Taraba': [
        ('Jalingo', CITY, None, 'zone5', 'Jalingo'),
        ('Wukari', TOWN, None, 'zone5', 'Wukari'),
        ('Bali', TOWN, None, 'zone5', 'Bali'),
        ('Gembu', TOWN, None, 'zone5', None),
        ('Suntai', TOWN, None, 'zone5', None),
    ],
    'Yobe': [
        ('Damaturu', CITY, None, 'zone5', 'Damaturu'),
        ('Potiskum', CITY, None, 'zone5', 'Potiskum'),
        ('Nguru', TOWN, None, 'zone5', 'Nguru'),
        ('Gashua', TOWN, None, 'zone5', 'Fika'),
        ('Fika', TOWN, None, 'zone5', 'Fika'),
    ],
    'Jigawa': [
        ('Dutse', CITY, None, 'zone5', 'Dutse'),
        ('Birnin Kudu', TOWN, None, 'zone5', 'Birnin Kudu'),
        ('Hadejia', TOWN, None, 'zone5', 'Hadejia'),
        ('Gumel', TOWN, None, 'zone5', 'Gumel'),
        ('Kazaure', TOWN, None, 'zone5', 'Kazaure'),
    ],
    'Katsina': [
        ('Katsina', CITY, None, 'zone5', 'Katsina'),
        ('Daura', TOWN, None, 'zone5', 'Daura'),
        ('Funtua', TOWN, None, 'zone5', 'Funtua'),
        ('Kaita', TOWN, None, 'zone5', 'Kaita'),
        ('Rano', TOWN, None, 'zone5', 'Rano'),
    ],
    'Kebbi': [
        ('Birnin Kebbi', CITY, None, 'zone5', 'Birnin Kebbi'),
        ('Yauri', TOWN, None, 'zone5', 'Yauri'),
        ('Argungu', TOWN, None, 'zone5', 'Argungu'),
        ('Bununu', TOWN, None, 'zone5', None),
        ('Zuru', TOWN, None, 'zone5', 'Zuru'),
    ],
    'Sokoto': [
        ('Sokoto', CITY, None, 'zone5', None),
        ('Tambuwal', TOWN, None, 'zone5', 'Tambuwal'),
        ('Illela', TOWN, None, 'zone5', 'Illela'),
        ('Wurno', TOWN, None, 'zone5', 'Wurno'),
        ('Gada', TOWN, None, 'zone5', 'Gada'),
    ],
    'Zamfara': [
        ('Gusau', CITY, None, 'zone5', 'Gusau'),
        ('Kaura Namoda', TOWN, None, 'zone5', 'Kaura Namoda'),
        ('Talata Mafara', TOWN, None, 'zone5', 'Talata Mafara'),
        ('Gumi', TOWN, None, 'zone5', 'Bungudu'),
    ],
    'Nasarawa': [
        ('Lafia', CITY, None, 'zone5', 'Lafia'),
        ('Keffi', TOWN, None, 'zone5', 'Keffi'),
        ('Akwanga', TOWN, None, 'zone5', 'Akwanga'),
        ('Karu', TOWN, None, 'zone5', 'Karu'),
        ('Nasarawa', TOWN, None, 'zone5', 'Nasarawa'),
    ],
    'Federal Capital Territory': [
        ('Abuja', CITY, None, 'zone5', 'Abuja'),
        ('Gwagwalada', TOWN, None, 'zone5', 'Gwagwalada'),
        ('Bwari', TOWN, None, 'zone5', 'Bwari'),
        ('Kuje', TOWN, None, 'zone5', 'Kuje'),
        ('Kwali', TOWN, None, 'zone5', 'Kwali'),
        ('Kujari', TOWN, None, 'zone5', None),
        ('Wuse', AREA, 'Abuja', 'zone5', None),
        ('Gidi', AREA, 'Abuja', 'zone5', None),
    ],
}
