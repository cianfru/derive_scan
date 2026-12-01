# Cowboy as a venue router: design

Owner, 1 December 2026: Elysium has a lot of attention, and Derive lists options on a limited set of coins. The idea is to route each trade to the venue with the best price, like 1inch does for swaps, and to launch Cowboy on Elysium while it stays neutral rather than becoming an Elysium-only app.

This document lays out the plan in three steps. Only step 1 is built: it reads prices and stores them, and it does not trade.

## What changed since routing was dropped

On 5 October 2026 multi-venue routing was dropped. Derive had about 88% of on-chain options volume, and no other venue sold the same product. That still holds for plain options. Hyperliquid has announced native options but has not launched them, and no venue on HyperEVM or Elysium offers options through request-for-quote.

The case is different for the Saloon's product, a higher or lower answer on a coin and a date. Three venues now sell something close to it:

| Venue | What it sells | Status |
| --- | --- | --- |
| Derive | A call or put spread. It pays in full beyond the zone and in part inside it, and can be sold back before 08:00 UTC. Dates run out to quarters, with any level on the strike grid. | Live; one tap through RFQ |
| Polymarket | Daily "Bitcoin / Ethereum above ___ on <date>?" questions. They pay $1 or nothing on Binance's close at noon New York time. | Live |
| Hyperliquid HIP-4 "Outcomes" | Fixed-range contracts without leverage. Market makers quote bundles of 2 to 5 through RFQ, and they settle on HyperEVM. | Testnet since February 2026; mainnet not confirmed |

A router therefore has a real job on higher/lower answers. It has none yet on plain options.

## Elysium

- **What it is.** Kinetiq's Layer 2 for Hyperliquid, an Arbitrum Orbit chain built with Conduit. It has been live since 9 November 2026 and uses HYPE as gas.
- **What it can do.** Contracts on it can read Hyperliquid's order books, prices, balances and positions, and drive orders there in about 100 ms while the user keeps custody.
- **Open point.** Sources disagree on whether that access is live now or arrives with an upgrade in early December.
- **Limits.** The market data is attested by Elysium's sequencer, not proven by Hyperliquid. Nothing on Elysium happens in the same step as on Hyperliquid, so a contract that sends an order cannot assume it filled.
- **Size.** About $8M was locked in it on 11 November. There is no options venue on it.

For Cowboy, Elysium is where a per-user smart account could trade Hyperliquid's markets (perps, HIP-4 outcomes and, later, native options) from one place. It is a venue Cowboy reaches, not the platform Cowboy belongs to.

## Positioning: neutral

Cowboy becomes "the best on-chain price for a view on any coin". Derive and Hyperliquid/Elysium sit side by side as venues. Cowboy stays the front end and the research, and the venue is shown on the ticket.

This lets Cowboy join the Elysium launch without becoming an Elysium app. It keeps the Derive relationship (referral, API Broker programme) intact. Nothing about the brand or the landing changes until there is a second live venue to route to.

## Step 1: the price board (built, read-only)

**Question.** For the same answer, which venue charges less, how often, and by how much? Step 2 is only worth building if the numbers show a second venue winning often enough.

**What runs.** `backend/venues_once.py`, with the pure logic in `derive/venues.py`.

1. **When.** It runs in the feed after each publish, once per Saloon price slot (every 15 minutes). It is a soft step: a Polymarket outage never fails a run.
2. **Matching.** For each BTC and ETH Saloon date, it reads Polymarket's daily event for the same calendar date (slug `bitcoin-above-on-<month>-<day>-<year>`, from the gamma API). It then matches every Saloon level whose centre equals a Polymarket strike.
3. **Pricing.** Both venues are priced for the same $100, fees included:
   - **Derive.** The answer's published legs, sized exactly as the ticket sizes them (`budgetTicket`): $0.50 base per leg, plus min(0.03% of the index, 12.5% of the price) per contract per leg.
   - **Polymarket.** The best ask (for No, 1 minus Yes's best bid), plus the taker fee from the market's own published schedule: rate × (p(1 − p))^exponent. That is 1% for crypto questions on 1 December 2026, down from 7% in October.
4. **Cost.** Each venue is measured against its own fair value:
   - Derive against its mark for the package.
   - Polymarket against its midpoint.

   The cost is the share of the $100 paid above fair value, and the lower share is the cheaper venue. Answers with a fair value outside 5c to 95c are left out. Where Derive offers one level in two zones, the cheaper zone stands for Derive.
5. **Files.**
   - Rows go to `venues/rows-YYYY-MM.jsonl` on the `data` branch.
   - `venues.json` goes to the app files: the latest slot, the last 7 days per coin, and each venue's status. HIP-4 reads "not tracked yet".
   - Nothing in the app reads it yet.

**What it compares, honestly.** The two products are not the same:

- Derive pays in part across its zone. It settles 9 hours earlier (08:00 UTC against 17:00 UTC in winter), on Derive's index rather than Binance.
- The board compares what each venue charges over its own fair value, not what each pays.
- A router that sends a user to Polymarket has to say all of this on the ticket.

**First reading (1 December 2026, 08:15 UTC slot, one slot only):** 39 answers matched.

| | BTC | ETH |
| --- | --- | --- |
| Answers compared | 25 | 14 |
| Polymarket cost less | 80% | 79% |
| Median paid above fair, Derive | 3.7% | 3.1% |
| Median paid above fair, Polymarket | 1.6% | 2.4% |

By price band, across both coins:

| Fair value | Answers | Polymarket cost less | Derive above fair | Polymarket above fair |
| --- | --- | --- | --- | --- |
| 5-25c | 12 | 67% | 5.7% | 5.4% |
| 25-75c | 16 | 75% | 2.7% | 1.9% |
| 75-95c | 11 | 100% | 3.3% | 0.8% |

- **Size.** Derive's top-of-book size was as low as $66 of payout on some answers. Polymarket held at least $16,000 per strike.
- **Against October.** Both venues are cheaper than in the October study, which found 14.1% above fair for Derive and 4.4% for Polymarket. Derive's book is tighter, and Polymarket's fee fell to 1%.
- **Caveat.** One slot is not a result. The board needs about two weeks before step 2 is decided.

**When step 1 is done.** Two weeks of slots, reported per coin and price band, with the share of answers where each venue costs less. Mainnet RFQ prices replace Derive's book where Saloon trades exist, since RFQ can only match or beat the book.

## Step 2: route answers (not built; needs the owner's approval)

The Saloon ticket names the venue with the lowest all-in cost for the chosen answer:

- **Ticket.** The cost on each venue sits side by side, with the differences said plainly (settlement time and reference, all-or-nothing against partial pay, selling back early).
- **Derive.** One tap, as today.
- **HIP-4 outcomes.** One tap from the user's own wallet once mainnet RFQ exists.
- **Polymarket.** Probably a link at first: one tap there needs Polymarket's order signing and an account per user, and its terms exclude some countries. This is the owner's and the lawyer's call.
- **Funding.** Funds sit where the trade happens. Moving cash from Derive to Hyperliquid took about 11 minutes when measured for Rysk, so the router compares only venues the user already holds money on. It suggests where to fund next, and never moves money on its own.
- **Fees and referrals.** No Cowboy fee. Each venue's referral or builder code is used where one exists (Derive's referral, Polymarket's builder fees, Hyperliquid's builder codes); the owner decides.
- **Testing.** Testnet first where a venue has one, as with Derive.

## Step 3: Cowboy on Elysium (not built; needs approval, an audit and legal review)

A per-user smart account on Elysium, owned by the user's wallet, trades Hyperliquid's markets through Elysium's order lane:

- HIP-4 outcomes, perps for coins Derive does not list, and Hyperliquid's native options when they launch.
- Cowboy never holds money or keys. The standing rules in `docs/next-stage-agent-and-social.md` (unified account) apply.
- Because Elysium cannot confirm a fill in the same step as the order, the account treats every order as unknown until Hyperliquid reports it, as the Saloon ticket already does.
- **Order of work:** a design document, an audit of the account contract, then the owner's lawyer, then a testnet pilot.

## Open questions for the owner

- Whether a router may send users to Polymarket at all (its terms, its geography, Cowboy's neutrality towards Derive).
- Whether to tell Derive about the board's results (it argues for cheaper narrow packages or an RFQ path for daily answers).
- When to contact Kinetiq about the Elysium launch, and whether to apply to its ecosystem programme, if it has one.
- HIP-4: the board adds it as a third venue once it is on mainnet. Hyperliquid's docs are to be read from source when it launches.

## Sources

- Kinetiq: [Elysium: a new era for Hyperliquid](https://kinetiq.xyz/blog/elysium-hyperliquid-l2) and the [Elysium docs](https://elysium.kinetiq.xyz/docs/what-is-elysium)
- QuickNode: [Elysium vs HyperEVM vs HyperCore](https://www.quicknode.com/blog/elysium-vs-hyperevm-vs-hypercore)
- Kann Audits: [Elysium security](https://kannaudits.com/blog/elysium-security-kinetiq-hyperliquid-l2)
- Zerion: [What is Elysium](https://zerion.io/blog/what-is-elysium/)
- Crypto Briefing: [Uniswap live on Elysium](https://cryptobriefing.com/uniswap-v2-v3-v4-live-elysium-hype/) and [Hyperliquid native ETH options](https://cryptobriefing.com/hyperliquid-native-ethereum-options/)
- Totalis: [How Hyperliquid works](https://www.totalis.trade/blogs/hyperliquid/what-is-hyperliquid)
- Polymarket docs: [Fees](https://docs.polymarket.com/trading/fees.md) and [Market details](https://docs.polymarket.com/market-data/market-details.md)
- Cowboy: `docs/polymarket-comparison.md` (October study) and `docs/competition.md`
