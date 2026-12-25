# Panna: features and rules

25 Dec 2026 · @Parag

**Panna** (पन्ना, “page”) is a voice reading companion: read a story aloud in one language and understand it in yours. It is for people reading in a language they aren’t fully comfortable in. Entry: Sarvam Year-End Hackathon, Read More Books track. The last full build day is 29 December.

## The experience

1. A closed book. One tap on the cover opens it and turns on mic and sound.
2. Your words appear like a printed page. Nothing else is on screen.
3. Ask for an explanation in your own words. The sentences turn into a story map.
4. Characters are joined by drawn lines, with events down the margin and a short summary.
5. Panna speaks the explanation.
6. Close the book and it asks 3 recall questions aloud.

## Features

### Must have

- Live text with automatic language detection.
- Voice intent: no buttons and no fixed command words.
- Story map: characters, relationships, events and summary.
- Explanation in Hindi by default, with 10 Indian languages and English available.
- Spoken explanation.
- Name correction and “who is this?” by voice.
- Spoken recall questions.

### If time is left

- Known names lift out of the page while text flows around them (Pretext).
- Word meanings on request.
- “Previously…” recap when a book is reopened.

### Not in this version

Plot diagram, login, book library, photo scan, mobile app.

## How Panna understands you

After each finished sentence, one call to Sarvam Prism decides what it is. The same call picks the language or character when needed.

| Intent | For example | What happens |
| --- | --- | --- |
| Story | “Explain yourself!” said Ravi. | Stays on the page |
| Explain | Wait, what just happened? | Builds or updates the map |
| Change language | Tamil mein batao | Redraws in Tamil |
| Who is | Yeh Ravi kaun hai? | Highlights and explains Ravi |
| Fix a name | It’s Raavi, not Ravi | Corrects the map |
| Pause | Ek minute | Stops adding to the story |
| Resume | Chalo, aage padhte hain | Starts adding again |
| Close | Bas, aaj ke liye itna | Asks recall questions |

- Send Prism the new sentence, the two before it, the pause length and the app’s current state.
- When unsure, treat it as story.
- Start with a 0.7 probability threshold, then tune it on 30 to 40 test lines.
- Confirm aloud before closing the book.
- Saying “Panna” is an optional hint, never required.
- A sentence shows as it is spoken. If it turns out to be a request, it fades off the page.
- Prism only picks from listed options. Sarvam-105B extracts a new name spelling.
- Requests work in English, 10 Indian languages and Hinglish. Reading works in more.

## Rules

### Language

- Reading can be in any of 22 Indian languages or English, including mixed speech.
- Explanation is in Hindi by default.
- It changes only when the reader asks. The book or a story line never changes it.
- The choice stays until the reader changes it.
- Offer all 10 Indian languages: Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil and Telugu, plus English.
- If another language is asked for, say so and keep the current one.
- Use everyday spoken language, with each language in its own script.
- Test all 10 once. Demo English, Hindi and Marathi.

### Story

- **No spoilers:** use only what has been read, even for famous books.
- **One person, one circle:** “Ravi”, “he” and “the boy” merge. If unsure, keep them apart and mark it “?”.
- Never invent a relationship.
- Relationship labels are 1 to 3 words.
- Show at most 8 characters at once and 3 lines of summary.
- The map grows with each paragraph and is never rebuilt from nothing.
- A correction from the reader always wins.

### Screen and sound

- One page, with no buttons and no split screen.
- Big movement happens only when an explanation is asked for.
- A small ink dot shows listening, thinking or speaking.
- The first page shows a few example phrases, printed like a preface.
- The mic stays off until the cover is tapped.
- While Panna speaks, it ignores the mic. A tap on the page interrupts.
- Sleep after 2 minutes of silence to save credits.

### Failures and safety

- If analysis fails, retry once and keep the old map.
- If the connection drops, keep the text and reconnect.
- A hidden spacebar shortcut asks for an explanation, for noisy demos.
- The API key stays on the server, never in the browser or the repo.
- Don’t save audio.

## Sarvam stack

| Job | Product | Settings |
| --- | --- | --- |
| Speech to text | Saaras `saaras:v4` realtime | `language_code=auto`, `mode=codemix`, names as `keyterms` |
| Intent | Sarvam Prism `sarvam-prism` | `POST /v2/systemone` |
| Story understanding | Sarvam-105B | JSON: characters, links, events, summary |
| Voice | Bulbul `bulbul:v4-flash` | Summary and questions |

Our own code draws the diagrams. A small backend holds the key.

## Leaderboard points

The leaderboard is 10% of the final score, and the judges’ review is the other 90%. Build quality comes first.

| Item | Points | Our plan |
| --- | --- | --- |
| Shipped | 50 | Deploy by 27 December |
| 4 Sarvam products | 35 | Assumes Prism counts |
| Commits on all 5 days | 40 | First commit on 25 December |
| 10 Indian languages | 20 | All in the language list |
| Live link | 10 | With deployment |
| Demo video | 10 | 29 December |
| README | 5 | Setup steps and demo |
| Feedback form | 10 | 29 December |
| Posts | 40 | 2 a day (maximum is 100) |
| Project score | up to 50 | From their review |

The target is 220 points plus the project score. Ties go to whoever sent an update or post first.

## Done when

- [ ] 3 paragraphs in a row create no duplicate characters.
- [ ] English and Marathi reading are both heard correctly.
- [ ] “Wait, what just happened?” builds the map.
- [ ] A character saying “explain in English” changes nothing.
- [ ] “Tamil mein batao” redraws the same people in Tamil.
- [ ] At least 36 of 40 test lines get the right intent, and none closes the book by mistake.
- [ ] All 10 Indian languages produce an explanation.
- [ ] Cutting the network during an explanation keeps the old map.

## Build order

| Date | Goal |
| --- | --- |
| 25 Dec | Public repo, live text, first update and post |
| 26 Dec | Prism intent and story JSON |
| 27 Dec | Story map, languages, live deployment |
| 28 Dec | Voice, recall, Pretext if ahead |
| 29 Dec | Testing, video, README, feedback, submit |

## Open questions

- [ ] Is the Luma registration confirmed? Leaderboard updates need that email.
- [ ] Solo or a team of up to 4?
- [ ] Does Sarvam Prism count as a separate product for points?

## Sources

- [Hackathon page](https://www.sarvam.ai/year-end-hackathon) and [FAQ](https://www.sarvam.ai/year-end-hackathon/faq)
- [Realtime speech-to-text API](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws)
- [Sarvam Prism](https://docs.sarvam.ai/api/token-factory/models/sarvam-prism)
- Point values: announcement on the hackathon Discord
