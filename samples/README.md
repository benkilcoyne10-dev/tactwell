Sample exports to try the health import with no Garmin account:

    python -m basil import-health samples/garmin_daily.csv
    python -m basil import-health samples/food_log.csv

Column names are matched loosely (Garmin Connect's own export headers work), and a sleep
column in minutes is converted to hours.
