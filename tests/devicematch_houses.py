"""Synthetic Home Assistant entity sets. Invented for tests; not taken from any real home."""


def e(eid, name, area=None):
    d = {"entity_id": eid, "name": name}
    if area:
        d["area"] = area
    return d


HOUSE_A = [
    e("light.kitchen_ceiling", "Kitchen Ceiling Light", "Kitchen"),
    e("light.kitchen_counter", "Kitchen Counter Light", "Kitchen"),
    e("light.living_room_lamp", "Living Room Lamp", "Living Room"),
    e("light.living_room_ceiling", "Living Room Ceiling Light", "Living Room"),
    e("light.bedroom_lamp", "Bedroom Lamp", "Bedroom"),
    e("light.bedroom_light", "Bedroom Light", "Bedroom"),
    e("light.hall", "Hallway Light", "Hallway"),
    e("light.porch", "Front Porch Light", "Outside"),
    e("light.dining", "Dining Room Chandelier", "Dining Room"),
    e("light.office_desk", "Desk Lamp", "Office"),
    e("switch.office_fan", "Office Fan", "Office"),
    e("switch.coffee", "Coffee Maker", "Kitchen"),
    e("switch.tree", "Holiday Tree Plug", "Living Room"),
    e("fan.bedroom", "Bedroom Fan", "Bedroom"),
    e("media_player.living_tv", "Living Room TV", "Living Room"),
    e("media_player.kitchen_speaker", "Kitchen Speaker", "Kitchen"),
    e("cover.garage", "Garage Door", "Garage"),
    e("cover.living_blinds", "Living Room Blinds", "Living Room"),
    e("lock.front", "Front Door Lock", "Entry"),
    e("lock.back", "Back Door Lock", "Entry"),
    e("climate.main", "Main Thermostat", "Hallway"),
    e("light.bath", "Bathroom Light", "Bathroom"),
    e("light.bath_mirror", "Bathroom Mirror Light", "Bathroom"),
    e("alarm_control_panel.house", "House Alarm", "Entry"),
    e("light.guest", "Lamp", "Guest Room"),
]

HOUSE_B = [  # numbered lights, plural group, names without areas
    e("light.lamp_1", "Lamp 1", "Living Room"),
    e("light.lamp_2", "Lamp 2", "Living Room"),
    e("light.lamp_3", "Lamp 3", "Bedroom"),
    e("light.strip", "LED Strip", "Bedroom"),
    e("light.ceiling", "Ceiling Light", "Kitchen"),
    e("light.ceiling_2", "Ceiling Light", "Bedroom"),
    e("light.kitchen_lights", "Kitchen Lights", "Kitchen"),
    e("switch.plug_a", "Smart Plug 1"),
    e("switch.plug_b", "Smart Plug 2"),
    e("switch.plug_c", "Smart Plug 3"),
    e("switch.plug_d", "Smart Plug 4"),
    e("switch.plug_e", "Smart Plug 5"),
]

HOUSE_C = []  # an empty house
