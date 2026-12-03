### HOME_CONTEXT:
System:
- location: lat=20.97657759288292, lon=105.78914422541857
Priority Room:
- id: r1 (name=Phòng khách, floor_id=f0)
Scenes:
- id: s0 (name=Tiệc)
- id: s1 (name=Về nhà)
- id: s2 (name=Ra ngoài)
- id: s3 (name=Ra ngoài)
- id: s4 (name=Về nhà)
- id: s5 (name=Sinh nhật)
- id: s6 (name=Ăn tối)
- id: s7 (name=Thư giãn)
- id: s8 (name=Đọc sách)
- id: s9 (name=Nghỉ ngơi)
- id: s10 (name=Tắt Về Nhà)
- id: s11 (name=Buổi sáng)
Traits:
- id: csAlarm
    type: bool
    desc: Read the door state (0 for closed, 1 for open).
- id: pirAlarm
    type: bool
    desc: Read the motion detection state (0 for no motion, 1 for motion detected).
- id: toggle
    type: int
    desc: Set the feature on or off (0 for off, 1 for on).
- id: humidity
    type: float
    desc: Read the current humidity level from the sensor (0 to 100).
- id: battery
    type: int
    desc: Read the current battery level of the device (0 to 100).
- id: temperature
    type: float
    desc: Read the current temperature value from the sensor.
- id: option
    type: int
    desc: Select one value for the feature; requires a list of labels.
- id: lux
    type: int
    desc: Read the current light intensity from the sensor.
- id: percent
    type: int
    desc: Set the value of the feature as a percentage (0 to 100).
- id: smokeAlarm
    type: bool
    desc: Read the smoke detection state (0 for no smoke, 1 for smoke detected).
- id: color
    type: string
    desc: Set the color for the feature in hexadecimal format (for example, black is 000000).
- id: range
    type: float
    desc: Set a value within a range for the feature; requires minimum, maximum, and step values.
Floors:
- id: f1 (name=Tầng 1)
- id: f0 (name=Tầng 17 CH24)
Rooms:
- id: r0 (name=Linhnt, floor_id=f1)
- id: r1 (name=Phòng khách, floor_id=f0)
Devices:
- id: d6 (name=Cửa chính, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
- id: d9 (name=Rèm vải, room_id=r1, room_name=Phòng khách)
        - feature: level, trait=percent, desc: 0 for fully open, 100 for fully closed.
        - command: stop
        - command: open
        - command: close
- id: d12 (name=Đèn Chùm, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
- id: d16 (name=Đèn ban công, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
- id: d17 (name=Hắt trần, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
- id: d18 (name=Downlight, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
- id: d46 (name=Nhóm hắt trần phòng khách, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
- id: d50 (name=Nhóm Downlight phòng khách, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
        - feature: brightness, trait=percent
        - feature: warm, trait=range, desc: The warm value represents the color temperature in Kelvin, ranging from 2700K to 6500K.
            min=2700
            max=6500
            step=100
- id: d52 (name=Nhóm RGB phòng khách, room_id=r1, room_name=Phòng khách)
        - feature: color, trait=color
        - feature: power, trait=toggle
- id: d56 (name=Điều hòa, room_id=r1, room_name=Phòng khách)
        - feature: power, trait=toggle
        - feature: mode, trait=option
            options: (auto=0, fan=6, heat=4, cool=3, dry=2)
        - feature: fan, trait=option
            options: (auto=10, level_1=3, level_2=5, level_3=7)
        - feature: temperature, trait=range
            min=16
            max=32
            step=0.5
        - feature: swing, trait=toggle
- id: d1 (name=Rèm trắng, room_id=r0, room_name=Linhnt)
        - feature: level, trait=percent, desc: 0 for fully open, 100 for fully closed.
        - command: close
        - command: stop
        - command: open
Cameras:
- id: d57 (name=Camera Phòng Họp, room_id=r4)
- id: d58 (name=Camera Bếp, room_id=-1)
- id: d59 (name=Camera Phòng Ăn, room_id=-1)
- id: d60 (name=Camera 95, room_id=-1)
- id: d61 (name=Camera Làm Việc, room_id=-1)
- id: d62 (name=Camera Cửa Ra Vào, room_id=r5)
- id: d63 (name=Camera 97, room_id=-1)
- id: d64 (name=Camera 090, room_id=-1)
- id: d65 (name=Camera 96, room_id=-1)
