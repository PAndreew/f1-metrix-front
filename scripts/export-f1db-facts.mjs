// Extract the small set of F1DB facts the site shows beside the model results:
// the current season calendar with circuit details, and world champions.
//
//   node scripts/export-f1db-facts.mjs path/to/f1db.db v2026.20.0
//
// Writes publication/f1db-facts.json. Use the same F1DB release as the model.
import { DatabaseSync } from "node:sqlite";
import { writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

function extractTeammateNetwork(db) {
  // Match entrants by race round as well as constructor: customer cars do
  // not make their drivers teammates. Keep retirements, but not non-starters.
  const rows = db
    .prepare(
      `
    SELECT DISTINCT r.id AS race, r.year, d.id, d.name, rr.constructor_id, e.entrant_id
    FROM race_result rr
    JOIN race r ON r.id = rr.race_id
    JOIN driver d ON d.id = rr.driver_id
    LEFT JOIN season_entrant_driver e ON e.year = r.year
      AND e.driver_id = d.id AND e.constructor_id = rr.constructor_id
      AND e.engine_manufacturer_id = rr.engine_manufacturer_id AND e.test_driver = 0
      AND instr(';' || e.rounds || ';', ';' || r.round || ';') > 0
    WHERE rr.position_text NOT IN ('DNP', 'DNPQ', 'DNQ', 'DNS')
    ORDER BY r.year, r.id, d.id
  `,
    )
    .all();
  const names = [],
    ids = new Map(),
    seasons = [];
  let year, race, drivers, pairs, teams;
  const flushRace = () => {
    const shared = new Set();
    for (const team of teams?.values() ?? []) {
      const members = [...team].sort((a, b) => a - b);
      for (let i = 0; i < members.length; i++)
        for (let j = i + 1; j < members.length; j++)
          shared.add(`${members[i]},${members[j]}`);
    }
    for (const key of shared) pairs.set(key, (pairs.get(key) ?? 0) + 1);
  };
  for (const row of rows) {
    if (row.race !== race) {
      flushRace();
      race = row.race;
      teams = new Map();
    }
    if (row.year !== year) {
      year = row.year;
      drivers = new Set();
      pairs = new Map();
      seasons.push({ year, drivers, pairs });
    }
    if (!ids.has(row.id)) {
      ids.set(row.id, names.length);
      names.push(row.name);
    }
    const id = ids.get(row.id);
    drivers.add(id);
    if (row.entrant_id) {
      const key = `${row.entrant_id}:${row.constructor_id}`;
      if (!teams.has(key)) teams.set(key, new Set());
      teams.get(key).add(id);
    }
  }
  flushRace();
  return {
    names,
    seasons: seasons.map(({ year, drivers, pairs }) => [
      year,
      [...drivers],
      [...pairs].map(([key, count]) => [...key.split(",").map(Number), count]),
    ]),
  };
}

export function extractFacts(db, sourceRelease) {
  const all = (sql, ...params) => db.prepare(sql).all(...params);
  const get = (sql, ...params) => db.prepare(sql).get(...params);
  const { year } = get("SELECT max(year) AS year FROM race");
  const races = all(
    `SELECT r.id, r.round, r.date, r.time, r.official_name, r.circuit_id,
            r.circuit_layout_id, r.course_length, r.turns, r.laps,
            g.full_name AS grand_prix, g.id AS grand_prix_id,
            c.full_name AS circuit, c.place_name, k.name AS country
       FROM race r
       JOIN grand_prix g ON g.id = r.grand_prix_id
       JOIN circuit c ON c.id = r.circuit_id
       JOIN country k ON k.id = c.country_id
      WHERE r.year = ? ORDER BY r.round`,
    year,
  ).map((r) => {
    const earlier = (column) =>
      get(
        `SELECT min(year) AS first, count(*) AS n FROM race
          WHERE ${column} = ? AND date < ?`,
        column === "circuit_id" ? r.circuit_id : r.grand_prix_id,
        r.date,
      );
    const here = earlier("circuit_id"),
      grandPrix = earlier("grand_prix_id");
    // Lap times come from the latest earlier race on the same layout.
    const winner = get(
      `SELECT r.year, rd.race_time_millis AS ms, rd.race_laps AS laps
         FROM race_data rd JOIN race r ON r.id = rd.race_id
        WHERE r.circuit_layout_id = ? AND r.date < ? AND rd.type = 'RACE_RESULT'
          AND rd.position_number = 1 AND rd.race_time_millis > 0 AND rd.race_laps > 0
        ORDER BY r.date DESC LIMIT 1`,
      r.circuit_layout_id,
      r.date,
    );
    const fastest = get(
      `SELECT r.year, rd.fastest_lap_time_millis AS ms, d.name AS driver
         FROM race_data rd JOIN race r ON r.id = rd.race_id
         JOIN driver d ON d.id = rd.driver_id
        WHERE r.circuit_layout_id = ? AND r.date < ? AND rd.type = 'FASTEST_LAP'
          AND rd.position_number = 1 AND rd.fastest_lap_time_millis > 0
        ORDER BY r.date DESC LIMIT 1`,
      r.circuit_layout_id,
      r.date,
    );
    return {
      round: r.round,
      name: r.grand_prix,
      officialName: r.official_name,
      // F1DB race times are UTC; a missing time means it is not yet announced.
      start: r.time ? `${r.date}T${r.time}:00Z` : null,
      date: r.date,
      circuit: r.circuit,
      place: r.place_name,
      country: r.country,
      lengthKm: r.course_length,
      turns: r.turns,
      laps: r.laps,
      firstRaceHere: here.first,
      racesHeldHere: here.n,
      grandPrixFirstHeld: grandPrix.first,
      typicalLap: winner
        ? { ms: Math.round(winner.ms / winner.laps), year: winner.year }
        : null,
      fastestLap: fastest
        ? { ms: fastest.ms, year: fastest.year, driver: fastest.driver }
        : null,
    };
  });
  const champions = {};
  for (const { driver_id, year: y } of all(
    "SELECT driver_id, year FROM season_driver_standing WHERE championship_won = 1 ORDER BY year",
  ))
    (champions[driver_id] ||= []).push(y);
  // Each title with the constructor the champion raced for most that season,
  // and the drivers of the same entrant and constructor who raced at least a
  // third as many rounds (so privateers in customer cars are not teammates).
  const entries = (y, constructor) =>
    all(
      `SELECT entrant_id, driver_id, rounds FROM season_entrant_driver
        WHERE year = ? AND constructor_id = ? AND test_driver = 0`,
      y,
      constructor,
    ).map((e) => ({ ...e, n: e.rounds ? e.rounds.split(";").length : 0 }));
  const titles = all(
    `SELECT s.year, s.driver_id, rr.constructor_id, c.name, count(*) AS n
       FROM season_driver_standing s
       JOIN race r ON r.year = s.year
       JOIN race_result rr ON rr.race_id = r.id AND rr.driver_id = s.driver_id
       JOIN constructor c ON c.id = rr.constructor_id
      WHERE s.championship_won = 1
      GROUP BY s.year, s.driver_id, rr.constructor_id
      ORDER BY s.year, n DESC`,
  )
    .filter((t, i, list) => i === 0 || list[i - 1].year !== t.year)
    .map((t) => {
      const car = entries(t.year, t.constructor_id),
        own = car.filter((e) => e.driver_id === t.driver_id),
        rounds = Math.max(...own.map((e) => e.n), 0),
        mates = new Map();
      for (const e of car)
        if (
          e.driver_id !== t.driver_id &&
          own.some((o) => o.entrant_id === e.entrant_id)
        )
          mates.set(e.driver_id, (mates.get(e.driver_id) ?? 0) + e.n);
      return {
        year: t.year,
        driverId: t.driver_id,
        constructorId: t.constructor_id,
        constructor: t.name,
        teammates: [...mates]
          .filter(([, n]) => n * 3 >= rounds)
          .sort((a, b) => b[1] - a[1])
          .map(([id]) => id),
      };
    });
  return {
    sourceRelease,
    season: year,
    races,
    champions,
    titles,
    teammateNetwork: extractTeammateNetwork(db),
  };
}

export function validateFacts(facts) {
  if (
    !facts ||
    !Number.isInteger(facts.season) ||
    !Array.isArray(facts.races) ||
    !facts.races.length ||
    typeof facts.champions !== "object"
  )
    throw new Error("Invalid F1DB facts");
  for (const r of facts.races)
    if (
      !Number.isInteger(r.round) ||
      !r.name ||
      !r.country ||
      !(r.lengthKm > 0) ||
      (r.start !== null && Number.isNaN(Date.parse(r.start)))
    )
      throw new Error(`Invalid race in F1DB facts: ${r.name ?? r.round}`);
  if (
    !Array.isArray(facts.titles) ||
    !facts.titles.every(
      (t) =>
        Number.isInteger(t.year) &&
        facts.champions[t.driverId]?.includes(t.year) &&
        t.constructorId &&
        Array.isArray(t.teammates),
    )
  )
    throw new Error("Invalid titles in F1DB facts");
  for (const years of Object.values(facts.champions))
    if (!Array.isArray(years) || !years.every(Number.isInteger))
      throw new Error("Invalid champion years in F1DB facts");
  if (facts.teammateNetwork !== undefined) {
    const { names, seasons } = facts.teammateNetwork ?? {};
    if (
      !Array.isArray(names) ||
      !names.every((n) => typeof n === "string" && n) ||
      !Array.isArray(seasons) ||
      !seasons.length
    )
      throw new Error("Invalid teammate network in F1DB facts");
    let last = 0;
    for (const [year, drivers, pairs] of seasons) {
      const members = new Set(drivers);
      if (
        !Number.isInteger(year) ||
        year <= last ||
        !drivers.length ||
        members.size !== drivers.length ||
        !drivers.every((id) => Number.isInteger(id) && Boolean(names[id])) ||
        !pairs.every(
          ([a, b, count]) =>
            a < b &&
            members.has(a) &&
            members.has(b) &&
            Number.isInteger(count) &&
            count > 0,
        )
      )
        throw new Error(`Invalid teammate network season: ${year}`);
      last = year;
    }
  }
}

const here = fileURLToPath(import.meta.url);
if (process.argv[1] && resolve(process.argv[1]) === here) {
  const [path, release] = process.argv.slice(2);
  if (!path || !release) {
    console.error(
      "Usage: node scripts/export-f1db-facts.mjs <f1db.db> <release>",
    );
    process.exit(1);
  }
  const db = new DatabaseSync(path, { readOnly: true });
  const facts = extractFacts(db, release);
  db.close();
  validateFacts(facts);
  const out = join(dirname(dirname(here)), "publication", "f1db-facts.json");
  const { teammateNetwork, ...otherFacts } = facts;
  // Keep the existing facts readable and store each indexed season on one line.
  const { names, seasons } = teammateNetwork;
  writeFileSync(
    out,
    `${JSON.stringify(otherFacts, null, 1).slice(0, -2)},\n "teammateNetwork": {\n  "names": ${JSON.stringify(names)},\n  "seasons": [\n${seasons.map((row) => `   ${JSON.stringify(row)}`).join(",\n")}\n  ]\n }\n}\n`,
  );
  console.log(
    `Wrote ${facts.races.length} ${facts.season} races and ${Object.keys(facts.champions).length} champions to ${out}`,
  );
}
