import { test } from "node:test";
import assert from "node:assert/strict";
import { confirmationCode, tripSteps, type TripEv } from "../src/lib.ts";

const TRIP: TripEv[] = [
  { id: "a", title: "Flight to Chicago (AA 4482)", location: "Denver DEN",
    start: "2026-11-27T17:33:00-06:00", end: "2026-11-27T19:52:00-06:00",
    description: "American Airlines confirmation IANNRF. Lands in Springfield (SGF) at 12:16 AM Sat Nov 28." },
  { id: "b", title: "Flight home: AA 3527 Chicago O'Hare to Springfield", location: "Chicago O'Hare ORD",
    start: "2026-11-27T23:00:00-06:00", end: "2026-11-28T00:16:00-06:00" },
];

test("confirmation codes from notes and emails", () => {
  assert.equal(confirmationCode("American Airlines confirmation IANNRF. Lands in Springfield"), "IANNRF");
  assert.equal(confirmationCode("Confirmation code: x7k2pq"), "X7K2PQ");
  assert.equal(confirmationCode("Your record locator is DLT4Z9"), "DLT4Z9");
  assert.equal(confirmationCode("confirmation number 123456"), "");  // all digits: an order number, not a locator
  assert.equal(confirmationCode("Your confirmation email is below"), "");
  assert.equal(confirmationCode(""), "");
});

test("the trip with boarding times, the connection's length and the code", () => {
  const now = new Date("2026-11-27T08:00:00-06:00").getTime();
  const trip = tripSteps(TRIP, now)!;
  assert.equal(trip.code, "IANNRF");
  assert.deepEqual(trip.steps.map((s) => s.label),
    ["Be at the airport", "AA 4482 departs", "Land in Chicago", "AA 3527 departs", "Land in Springfield"]);
  const [airport, first, , second] = trip.steps;
  assert.equal(airport.at, new Date("2026-11-27T15:33:00-06:00").getTime());
  assert.match(first.sub!, /^Denver DEN · boards \d{1,2}:03 [AP]M$/);
  assert.match(second.sub!, /^3 h 08 m connection in Chicago · boards \d{1,2}:30 [AP]M$/);
  assert.equal(tripSteps(TRIP, new Date("2026-11-28T01:00:00-06:00").getTime()), null);  // landed: no card
  assert.equal(tripSteps([], now), null);
});
