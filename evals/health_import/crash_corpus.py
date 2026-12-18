"""Every crash kind the importer fuzzer found: the shortest input for each. Written by fuzz_import.py --save.

Kept as Python so a release zip holds nothing shaped like a health export. Synthetic data only.
"""

CRASHES = [
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'workout minutes is impossible (over 1440)', 'input': '<?l?><HealthData e="e"><Workout v="" duration="1441" me="" startDate="2026-03-07 23:20:00 -0800" endDate="2026-03-08 00:10:00 -0800"/>'},
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'workout kcal is negative', 'input': '<?l ?>\n<HealthData le="e"><Workout le="5" lD="" totalEnergyBurned="-1" totalEnergyBurnedUnit="kcal" e="Sh" startDate="2026-03-03 17:00:00 -0600" endDate="2026-03-03 17:30:00 -0600"/>'},
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'steps is impossible (over 500000)', 'input': '<?l ?><HealthData e=""><Record type="HKQuantityTypeIdentifierStepCount" u="" unit="count" startDate="2026-03-09 12:00:00 -0600" endDate="2026-03-09 12:30:00 -0600" value="99999999"/>'},
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'workout minutes is negative', 'input': '<?l ?>\n<HealthData le="e"><Workout v="" duration="-1" e="10" te="Sa" startDate="2026-03-07 23:20:00 -0800" endDate="2026-03-08 00:10:00 -0800"/>'},
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'workout kcal is impossible (over 20000)', 'input': '<?l ?>\n<HealthData le="e"><Workout we="HK" d="" t="m" totalEnergyBurned="999999" totalEnergyBurnedUnit="kcal" e="Sa" startDate="2026-03-05 07:00:00 -0600" endDate="2026-03-05 07:45:00 -0600"/>'},
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'workout km is impossible (over 1000)', 'input': '<?l ?>\n<HealthData le="e"><Workout wi="m" totalDistance="1441" totalDistanceUnit="km" e="Sh" startDate="2026-03-07 23:20:00 -0800" endDate="2026-03-08 00:10:00 -0800"/>'},
    {'target': 'apple', 'file': 'apple_export.xml', 'kind': 'rule', 'where': '', 'msg': 'workout km is negative', 'input': '<?l ?>\n<HealthData le="e"><Workout wi="m" totalDistance="-1" totalDistanceUnit="km" t="S" startDate="2026-03-07 23:20:00 -0800" endDate="2026-03-08 00:10:00 -0800"/>'},
    {'target': 'whoop', 'file': 'whoop/workouts.csv', 'kind': 'rule', 'where': '', 'msg': 'a workout offset is not +-HH:MM within 14 hours', 'input': ',Cycle timezone,Workout start time,Activity name\n,-1430,2026-3-3 3:0,'},
    {'target': 'whoop', 'file': 'whoop/workouts.csv', 'kind': 'OverflowError', 'where': 'whoop.py:149', 'msg': 'date value out of range', 'input': ',Cycle timezone,Workout start time,Activity name\n,+1401,9999-12-31 13:0Z,'},
    {'target': 'whoop', 'file': 'whoop/sleeps.csv', 'kind': 'rule', 'where': '', 'msg': 'nap_minutes is impossible (over 1440)', 'input': ',Cl,,Wake onset,%,Asleep duration (min),,L),,R,Nap\n2Z,,2Z,2026-03-04 20:40,,40,40,,,,true\n,U-,,2026-03-04 20:40:00Z,,1440,,,,,true'},
    {'target': 'whoop', 'file': 'whoop/workouts.csv', 'kind': 'rule', 'where': '', 'msg': 'workout minutes is impossible (over 1440)', 'input': ',,Workout start time,Workout end time,Activity name\n,,2026-3-5 0:0,9999-1-1 5:0,'},
    {'target': 'garmin', 'file': 'garmin/summarizedActivities.json', 'kind': 'ValueError', 'where': 'garmin.py:122', 'msg': 'cannot convert float NaN to integer', 'input': '[{"":[{"":1,"":0,"":0,"":""},{"":1,"":"","":0,"":0,"beginTimestamp":NaN},{"":""}]}]'},
    {'target': 'garmin', 'file': 'garmin/summarizedActivities.json', 'kind': 'OverflowError', 'where': 'garmin.py:122', 'msg': 'cannot convert float infinity to integer', 'input': '[{"":[{"":1,"":0,"":0,"":""},{"":1,"":"","":0,"":0,"beginTimestamp":1e39},{"": "200"}]}]'},
]
