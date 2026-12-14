# Observations are standing figures, not snapshots

## Intent and why

The environment genesis wrote observations that describe the weather of the start date (snow depth in the clearing of Hesk, night frost "in April", meltwater in the Tarn Water). A tick spans from one day to many years, and other agents copy figures from an observations file, so a figure tied to a day of the year is useless and misleading. An observation must hold for the whole period, whatever day of the year it is read.

## Goals / non-goals / anti-goals

- Goal: every observations line is a standing figure: a mean, a total, an extent, a share, a stock, a rate, a trend, a ranking.
- Goal: Economy observations carry no exact prices; they carry the overall trade situation, trends, shares, volumes in words or round figures, and rankings.
- Non-goal: no code change, no new lint. A month-name lint was considered and rejected: a tick whose observations file still fails after the lint revisions fails outright (§7.10), so a false positive would kill a tick.
- Anti-goal: do not make observations empty. Seasonal norms stay allowed when they name the season and say "usual".

## Approaches

1. Prompts and spec only (chosen). One shared rule, per-domain wording, better examples.
2. Prompts, spec and a month-name lint. Rejected for now (see above); reconsider if the mistake recurs.
3. Remove the date from the header. Rejected: the genesis check and the tick lint use it, and it is useful to other agents.

## The rule (same text everywhere, domain sentence added)

An observation is a standing figure, not a snapshot. Test: move the header date to any other day of the year, or to any other year of the period; the line must stay true. If it does not, it is weather or a passing state: leave it out (a long-running condition goes to `ongoing`, a notable one to the report). A quantity that swings with the seasons is given as its mean over the year, or as its usual value for a named season, never as its value on the day. Do not write "still", "now", "currently", "this spring" or a month name.

Per domain:

- Environment: climate means, annual totals, extents, shares, rates of slow change, stocks, rankings. A fixed measure that no tick changes (the height of a mountain) goes to canon.
- Economy: no exact prices. A price appears only as a trend or a level in words relative to the usual one; a shortage or glut with a start and an end goes to `ongoing` or the report. Output and volume are annual or typical, in words or round figures.
- Population: a headcount counts residents, not a fair-day crowd or a winter camp; rates are averages over the period.
- Conflict: say whether a figure is standing strength or peak muster.
- Arcana, Culture, Factions: the shared rule, in short.

## Where it goes (my calls)

- Spec §7.10: a new bullet "Standing figure". The Economy change also edits the places that name prices as an observed figure (the §7.1/§7.10 lists of moving figures).
- The 7 domain system prompts and the 7 genesis prompts: the rule in the Observations section and a line in "Mistakes to avoid".
- `Domain-explore-prompt.md`: the same rule, because an explore call may change one observations line.
- Examples replaced: Environment "River levels at midsummer: Karth 2 m, Velm 1 m, Sorn 3 m" becomes "In a usual thaw the Karth rises about 2 m above its summer level."; Economy "A sack of Velm salt costs about twice its normal price since the pass closed." becomes a trade-situation or trend line.
- Economy prompts no longer say that Economy is "the only source of prices" that others copy; other agents do not quote exact prices.
- Existing world: the three snapshot lines are removed by hand, and Kukur's height moves to canon. This is outside the prompts and is done only if the user asks.

## Left to the builder

Exact wording per domain, and which sentences in the Economy prompts and in spec §7.1/§7.10 name prices and need the same edit.
