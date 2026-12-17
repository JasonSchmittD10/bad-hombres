# The playoffs (weeks 15-17)

The regular-season routines stop after Week 14: their scripts refuse anything but six games
and twelve managers, and that guard stays. The playoffs run beside them, on
`scripts/playoffs.py` and `data/playoffs.json`. `data/week.json` stays on Week 14, final, until
next season; only its `nextGame` moves.

Considered and passed over: loosening the six-game checks in the regular scripts (weakens them
for next season), and writing the posts by hand each week (nothing would guard against a double
post). The price of a separate track is a second, smaller set of tasks.

| Task | Fires | Job |
|---|---|---|
| `bad-hombres-playoff-preview` | Thu noon | sync, Wes's lock, the preview article, group chat, Instagram |
| `bad-hombres-playoff-watch` | Fri and Mon 12:20am | sync and push; Monday only, the Monday Night Watch if a bracket game is undecided |
| `bad-hombres-playoff-recap` | Tue 7am | sync, grade the lock, the recap article, group chat, Instagram |

The championship is Week 17; the recap on Jan 5, 2027 is the last run, and it switches the three
tasks off. The season close-out runs at 10am that day.

## Rules Jason approved (Dec 2026)

- **Bracket games only.** Yahoo's consolation games are ignored, everywhere, and so is the
  fifth-place game in Week 16 (recorded for the record book, never covered).
- **Places 7-12 are the regular-season order**, as the record book has always had it. Yahoo's own
  final ranks 7-12 come from the consolation bracket: never use them. Matt runs the Beer Mile.
- **Big Dick and Little Bitch of the Week** are the high and low scores among bracket teams.
- **No weekly bonus, no Power Lines, no Beer Mile section, no pick'em.** Never record a Game of
  the Week for weeks 15-17: the homepage would open picks nobody can grade.
- **Pastor Wes's Lock carries on** and counts toward his record. He may pick his own game.
- By-laws section 12: top two seeds get byes, the bracket reseeds, a tie goes to the higher seed.

## Commands

```bash
scripts/playoffs.py sync                      # Yahoo -> data/playoffs.json; ESPN -> nextGame
scripts/playoffs.py facts                     # the writer's brief, with lineups for a finished round
scripts/playoffs.py lock "A over B" "quote"   # preview only
scripts/playoffs.py grade                     # recap only
scripts/playoffs.py watch                     # Sunday night's facts
scripts/playoffs.py render preview|recap      # social/stats-playoffs-wN-<kind>/slide-*.jpg
scripts/playoffs.py post thread|ig preview|recap
scripts/playoffs.py post watch FILE
scripts/playoffs.py check [--posted KEY ...]  # before every push, after scripts/check.py
scripts/playoffs.py places                    # the final order, once the championship is played
```

Put `DRY_RUN=1` in front of any `post` to read it without sending. Ledger keys: `opener-wN`,
`ig-stats-playoffs-wN-preview`, `mnf-wN`, `recap-/story/week-N-recap/`,
`ig-stats-playoffs-wN-recap`.

`sync` works on the open round, the first one that isn't final. It checks Yahoo's games against
the pairings the by-laws give and refuses if they disagree; that means the rules or Yahoo's
settings are wrong, and Jason decides which. Yahoo can take until Tuesday morning to mark a week
final.

## The articles

VOICE_GUIDE.md rules both, "The October 2026 reset" and the Nov 23 follow-up first. Mike Hunt
writes them; Pastor Wes's Lock is Wes's. Slugs `week-N-preview` and `week-N-recap`, kickers
exactly `Week N · The Preview` and `Week N · The Recap` (the homepage reads them). Jason is
always third person.

**Preview, 300-500 words:** the intro (no header) · **The Games**, each bracket game of the round,
three or four sentences · **Pastor Wes's Lock of the Week**, unchanged · sign-off *Lineups lock at
kickoff. Set them.* Teams on a bye get a line. No pick'em link.

**Recap, 350-600 words:** the lede (no header) in the take shape · **The Awards**, Big Dick and
Little Bitch · **The Other Game** (Weeks 15 and 16: whichever game the lede wasn't about; Week 17:
**Third Place**) · **What's Next**, the next round's games and why to watch (Week 17: **The
Champion**, the season he had; it carries the sincere beat). Wes's lock gets one honest sentence.

**Instagram** (public: nothing from the chat, first names and team names, no @ in the caption).
Preview: Scott Van Pelt's One Big Thing, 250-700 characters, unsigned, Wes's lock stated flat with
his record. Recap: Peter King, 400-1,000 characters, hook first, "Full recap: link in bio." Both
end with 3-5 hashtags on their own line. Captions go in the render folder's `caption.txt`.
