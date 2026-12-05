# Demo script (about 4 minutes)

Before going on stage: `npm run dev`, open <http://localhost:5173>, wait for **API + model online** (green, top right),
then **Demo control → Reset & seed demo**. Use a 1400 px wide window or wider on the projector.

## Story A · happy path (must work)

1. **Pharmacy counter** tab. Amount `800`, class *Cardiovascular (chronic)*, phone `212661234567` (Salma). Click **Check & quote**.
   - Say: "InsureTK checks Salma's AMO coverage with the insurer, scores the claim: 96% likely to be accepted, refund 560 MAD in about 15 days."
   - Point at the two big boxes: **Patient pays 296 MAD · CIH pays the pharmacy 504 MAD now.** Fee 1.86 MAD, annual rate 9%.
2. Click **Patient accepts · generate QR & pay**. The QR appears (MCC 5912), the timeline ticks:
   patient paid share → CIH disbursed 504 → claim filed. "The pharmacy got 800 MAD, like any normal sale."
3. **Demo control → Accept (refund 560)**.
4. **Patient phone** tab: balance 758.14 MAD; history shows "Refund 560 → CIH 505.86 · you keep 54.14". Credit line back to 0 used.
5. **Ops** tab: advance #1 `REPAID`, repaid 505.86, fees 1.86, score 0.96 with reasons.

Alternative for step 1-2: **Demo control → A · Happy path** runs the sale in one click.

**Realistic insurer version of step 3** (shows the jury that the insurer is a separate system):
open the **Insurer · CNSS** tab. Say: "This is the insurer's own portal. It sees the claim, not CIH's credit."
Click the claim: the automatic checks are all green and the tariff gives 560 MAD (70% of 800). Click **Approve**.
Nothing moves until the insurer pays: click **Run payment batch (1)**. The refund lands in Salma's wallet and the
advance turns `REPAID` in **Ops**. To show a rejection with a reason, click **Reject** with reason
*PIECES_MANQUANTES* instead: **Ops** and **Patient phone** show the reason, and the 3-instalment plan starts.

## Story B · rejected claim (must work)

1. **Demo control → Reset & seed demo**, then **B · Rejected claim** (sale + CNSS rejects).
2. **Ops**: status `IN_INSTALMENTS`, owed 505.86. **Patient phone**: 3 × 168.62 MAD, "No penalty".
3. **Demo control → Fast-forward 30 days** three times: each instalment turns `PAID`; after the third, the advance is `REPAID`.
   Say: "Reminders stay private to the patient: no bad-payer lists, no third parties."

## Story C · anomaly held for review (must work)

1. **Demo control → C · Anomaly** (or on the counter: `1500`, *Biotherapy*, phone `212662345678`).
2. The quote turns purple: **REVIEW**, "ANOMALY: 3 purchases of high-price class BIOTHERAPY in 7 days". Advance 0: Youssef pays full price, as today.
3. **Ops → Review queue** shows the case with the model's reasons.

## Story D · pharmacy mode for costly drugs (stretch)

1. **Demo control → D · Invoice advance**.
2. **Pharmacy counter** right column: *Invoice advances* shows 12,000 MAD → 9,600 MAD advanced, fee 144 MAD (BaaS e-invoice + financing).

## Extras for questions

- **"Who can use this?"** Demo control → **Patient onboarding · insurer eligibility**. Click a preset, then
  **Onboard & verify**: *Nadia* (rights closed), *Omar* (not a member), *Amine* (wrong CIN), *Leila* (mutuelle
  that isn't a partner). Each gets no credit line. Then try a sale for her phone at the Counter: refused,
  "pays full price as usual". Say: "CIH only advances against a refund a partner insurer will actually pay."

- **Closed AMO rights**: Insurer tab → Member registry → **Close rights** for a member. Their next quote gets no
  advance, because the coverage check fails.

- **Fire sample webhook (signed now)**: the backend verifies the HMAC, stores the event, answers in milliseconds. Fire it twice: the second is a duplicate.
- **Replay documented vector**: rejected with 401 because its timestamp is outside the 5-minute window (set `WEBHOOK_TOLERANCE_SECONDS=0` to accept it; the unit test checks the documented signature).
- **BaaS Prefer scenario**: choose `code=200, example=non_eligible`, Apply, run story D → *NOT_ELIGIBLE*. Set back to *None*.
- **Patient phone → Read the offer terms**: French / Arabic toggle, fee and rates shown before acceptance.
- **Patient phone → Karim adds 200 MAD**: family health pot (wallet-to-wallet).
- **Patient phone → Delete my data**: BaaS DeleteSubjectData; ledger rows kept (legal retention), pseudonymised.
- **Audit trail** (Demo control, right): every state change, with actor (CIH, patient, CNSS, insuretk).

## If something breaks

- Red "API offline": the backend is still loading the models (about 10 s after start) or crashed: check the `[backend]` lines in the terminal.
- A step fails with a wallet error: **Reset & seed demo** and run the story again.
- Backup: the 60-second screen recording.
