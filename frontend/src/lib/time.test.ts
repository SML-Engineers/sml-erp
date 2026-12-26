import { addDays, daysBetween, factoryNow, factoryToday, formatDate, formatDateTime, formatTime, normaliseTime } from "./time";

test("moments show in Sri Lanka time on the 24-hour clock, whatever the PC's time zone", () => {
  // 15:30 UTC is 21:00 in Sri Lanka (UTC+05:30); 18:31 UTC crosses midnight there.
  expect(formatDateTime("2026-11-12T15:30:00Z")).toBe("2026-11-12 21:00");
  expect(formatDateTime("2026-11-12T18:31:00Z")).toBe("2026-11-13 00:01");
  expect(formatDate("2026-11-12T18:31:00Z")).toBe("2026-11-13");
  expect(formatTime("2026-11-12T08:15:00+05:30")).toBe("08:15");
  expect(formatDateTime(null)).toBe("");
  expect(formatDateTime("not a date")).toBe("");
});

test("today is the factory's date", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-12T19:00:00Z")); // 00:30 on the 13th in Sri Lanka
  expect(factoryToday()).toBe("2026-11-13");
  vi.useRealTimers();
});

// Round 10: date boxes used the PC's own clock; a PC in Australia could start on another day.
test("this month and last month are the factory's, whatever the PC's clock", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-30T19:00:00Z")); // 00:30 on 1 December in Sri Lanka
  const now = factoryNow();
  expect([now.getFullYear(), now.getMonth() + 1, now.getDate()]).toEqual([2026, 12, 1]);
  vi.useRealTimers();
});

test("a typed time is tidied into HH:MM", () => {
  expect(normaliseTime("830")).toBe("08:30");
  expect(normaliseTime("1730")).toBe("17:30");
  expect(normaliseTime("8:5")).toBe("08:05");
  expect(normaliseTime("08.30")).toBe("08:30");
  expect(normaliseTime("25:00")).toBe("25:00");
  expect(normaliseTime("")).toBe("");
});

test("days are added to a date and counted between dates", () => {
  expect(addDays("2026-11-19", 14)).toBe("2026-12-03");
  expect(addDays("2026-12-25", 7)).toBe("2027-01-01");
  expect(addDays("2027-02-27", 2)).toBe("2027-03-01");
  expect(daysBetween("2026-11-19", "2026-12-03")).toBe(14);
  expect(daysBetween("2026-11-19", "2026-11-19")).toBe(0);
  expect(daysBetween("2026-11-19", "2026-11-18")).toBe(-1);
  expect(daysBetween("", "2026-11-18")).toBeNull();
});
