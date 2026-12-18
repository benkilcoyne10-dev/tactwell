# Noticed: how the home is lived in

Tactwell notices habits in how a home is used, from what Home Assistant already reports, and offers to take over one
thing at a time. Each offer is one finished house rule, with its evidence ("13 weekday mornings of 17") and a dry run
over the past week. Nothing is set up by hand and there is no YAML.

## Turn it on

It starts off. The Noticed card on Today has the switch. The card is there when house rules are on
(`BASIL_AUTOMATIONS=on`, set by the home voice pack) or in the demo house.

In the demo house the card opens on a sample home with 60 made-up days, labelled as such. "Take it over" makes a
real rule in the simulated house and plays the light, so it can be felt in the first minute with no hardware. Nothing
from the sample is written to the history.

## What it keeps

While it is on: each change of motion, doors, lights and plugs, this PC in use or idle (Windows), and the phone home or
away, with its time. 60 days, on this PC only, in the `sense_events` table. "Delete what it kept" on the card, or
"How the home is lived in" on What I keep, removes it all, with any open offer.

It never reads or learns locks, garage doors, alarms or cameras, by kind and by name. It keeps no "who". It keeps
nothing while guest mode is on or while Home Assistant is unreachable; those spans are marked as gaps, so a gap is not
read as a habit stopping. Changes Tactwell made itself (its own rules, scenes, the demo) are kept as "app" and never
learned as a habit; Home Assistant's own automations are told apart by their context.

## What it finds

Plain code in `basil/senses/finder.py`, no model:

- time-of-day habits ("the porch light goes on around 4:40 PM"), and around sunset or sunrise;
- "B follows A within N minutes" (walking in, then the light; the bedroom light, then the living room off);
- weekdays against weekends, each counted on its own;
- getting home and leaving, from the door or the phone. A phone is often seen a few minutes after its owner walks in,
  so a light up to 12 minutes before the phone still counts as coming home;
- a habit that moved for good (the wake-up an hour later): once the old time has stopped (under 30% of its last
  two weeks) and the new one holds, the new time is offered even though the old one was offered before. A time it
  moved away from may be asked about again once (a wake-up that moved and came back); a third time there means two
  habits taking turns, and it is not asked. An arrival never counts as moved: it has no set time, its middle wanders;
- the day winding down: the evening's last lights (the bedroom on, then the living room off), and when the house
  goes to sleep.

Noise it handles: pets and stray walk-ins (a habit needs 55% of visits, not every one), several people, sensors that go
offline (those days don't count) or drift, holidays (left out), clock changes (local time), habits that stopped
(recent days must still hold). A habit needs at least 10 days of history and 7 hits at 70% or more.

Mining 60 days of a busy simulated home (12,704 events) takes under half a second on this PC.

## The offer

- At most one a week, between 9 AM and 8 PM, never in quiet hours, never while guests are over, the house is
  asleep, or nobody is home.
- Three answers: **Take it over** (the rule shown, with its dry run, is saved and switched on), **No** (that habit
  is never offered again, not even after it moves), **Keep it as mine** (the person likes doing it: nothing for that light is offered again).
- Taking it over is a press on the card. A spoken yes does not take one.
- An offer that starts from someone coming or going shows counts only, never the days and times, so it does not tell
  one person another's movements.
- Offers only switch lights on or off. Learned behaviour never loosens what still waits for
  a yes (anything that unlocks, opens, disarms, sends, spends or deletes).

## When a rule keeps being undone

If the person puts a rule's light back within ten minutes on 3 of its last 5 runs, the card asks: a narrower version
when the undone runs have something in common (only on weekdays, only between two times), stop it, or leave it.
"Leave it" is not asked again until the rule runs again.

## The room, and the sleeping house

`Senses.room_now()` gives where someone probably is: `{room, sure, confidence, why, asleep, since}`. `sure` is
`"sure"` only from a voice just heard at a station named for that room, `"probably"` from motion and lights, and
`"unknown"` otherwise, or whenever noticing is off. Anything said from it uses "probably".

`Senses.asleep()` is true once the house has been dark and still for a while in the evening, and stays true until
someone turns a light on or speaks (motion alone, a pet, does not wake it). Notices keep quiet then, as in quiet hours.

Interface for other parts (companion, learns): `basil.senses` on the app is `None` when the card isn't there; otherwise
call `room_now()`, `asleep()` and `speak_room(rooms_with_speakers)`. The bus topic `senses.changed` fires when the card's
state changes. Senses does not own corrections in general: it only watches whether its own rules' lights get put back.

Asked aloud, "what have you noticed?" reads the open offer and "is the house asleep?" answers with "probably". It never
says which room anyone is in.

## Proof

`python -m basil.senses.homes 500 10` simulates 11 homes for 60 days with known routines and realistic noise (pets,
several people, shift work, bulbs that drop out, flaky sensors, a home with no sensors at all, late nights, a wake-up
that moves an hour, a phone seen late, and a home with no habits at all), 10 runs each, and judges strictly: a light at
the right time described by the clock instead of by walking in or coming home counts as false. "Offered" is the share
of true habits put to the person by the weekly offer at some point. Fresh seeds 500 to 509, not used for tuning, with
the earlier code on the same seeds in brackets:

| Home | True habits | Found | Offered | False offers a week |
|---|---|---|---|---|
| flat | 5 | 88% | 78% (76%) | 0.01 (0.01) |
| family | 6 | 88% | 87% (87%) | 0.09 (0.09) |
| pets | 4 | **78%** | 88% (88%) | 0.07 (0.07) |
| shifts | 2 | 90% | 100% (95%) | 0.03 (0.03) |
| bulbs | 4 | 95% | 100% (98%) | 0.03 (0.04) |
| flaky | 4 | 98% | 100% (98%) | 0.01 (0.01) |
| no_sensors | 2 | 90% | 95% (50%) | 0.00 (0.00) |
| late | 4 | 88% | 100% (98%) | 0.11 (0.17) |
| moved | 2 | 95% | 90% (50%) | 0.07 (0.09) |
| commute | 2 | 100% | 100% (85%) | 0.07 (0.10) |
| quiet | 0 | | 0 offers | 0.00 |
| all | | **90%** | | **0.05** (0.06) |

The pets home is still under the target, so pets make it weaker: the cats' kitchen motion weakens the link to walking
in, so the kitchen habit is often found by the clock ("around 6:20 AM"), which the strict judge counts as false. Its
10:30 PM "living room off" is now missed far less: days when the light was already off hours earlier no longer count
against it (`ALREADY_S`). The "bulbs" home used to have a front-door sensor in the simulator by mistake; it has none now.
A phone that is always late makes an arrival rule that would do nothing (the person was first), so its dry run is
empty and it is not offered. The no-sensors home is asked 3.4 times per run against 1.9 before the came-back rule:
its PC start moves between two times, so it is asked again, never wrongly.
These are simulated homes; no real home's data was used.

## Not handled yet

- PC in use or idle on the Mac.
- More than one person with their own phone: presence is the house's, not each person's.
- Offers that switch a plug: house rules can't switch plugs yet.
- A rule that sets a light's level or colour.
