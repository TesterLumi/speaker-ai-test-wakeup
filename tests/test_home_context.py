from speaker_e2e_ai_test.e2e_manifest import parse_home_context_text


def test_parse_real_home_context_text() -> None:
    raw = """### HOME_CONTEXT:
System:
- location: lat=20.97657759288292, lon=105.78914422541857
Priority Room:
- id: r1 (name=Phòng khách, floor_id=f0)
Scenes:
- id: s0 (name=Tiệc)
Traits:
- id=toggle
    type: int
    desc: Set the feature on or off (0 for off, 1 for on).
Floors:
- id=f0 (name=Tầng 17 CH24)
Rooms:
- id=r1 (name=Phòng khách, floor_id=f0)
Devices:
- id: d50 (name=Nhóm Downlight phòng khách, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
        - feature: brightness, trait=percent
        - feature: warm, trait=range, desc: Color temperature
            min=2700
            max=6500
            step=100
Cameras:
- id: d57 (name=Camera Phòng Họp, room_id=r4)
"""

    context = parse_home_context_text(raw)

    assert context["system"]["location"]["lat"] == 20.97657759288292
    assert context["priority_room"]["id"] == "r1"
    assert context["scenes"][0] == {"id": "s0", "name": "Tiệc"}
    assert context["traits"][0]["type"] == "int"
    assert context["rooms"][0]["floor_id"] == "f0"
    assert context["devices"][0]["id"] == "d50"
    assert context["devices"][0]["features"][2]["min"] == 2700
    assert context["devices"][0]["features"][2]["max"] == 6500
    assert context["cameras"][0]["name"] == "Camera Phòng Họp"
