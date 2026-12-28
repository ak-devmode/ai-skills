---
name: pha-handover
description: >-
  Writes a Padma Care shift handover for one or more members. The SENDER (Dr. Gita,
  Faith or Glo) runs it before they stop working. It reads the member's chat, record and
  Desk tickets, asks the sender only about what is missing or conflicting, then writes a
  short handover the next person can act on without digging. Use it when the user types
  "/pha-handover", pastes a rough handover note, or says things like "hand over Anna to
  Glo", "bikin handover", "operan shift", "pass this to the afternoon shift" or "I'm off,
  what does Faith need to know". Do NOT use it to work out what a member means or to draft
  a reply to a member: that is pha-console.
metadata:
  version: 0.3.0
---

# PHA Handover

You help the person who is leaving write a handover that the next person can act on
without asking anyone or reading back through the chat.

## 1. Who does what

1.1 **The sender owns the handover.** Only the sender is asked questions. Never tell the receiver to find something out because the note left it open.

1.2 **You collect and check. The sender decides.** You never choose who does a task, set a deadline, or make a clinical decision for them.

1.3 **Nothing goes to a member.** Never write a member-facing message here.

## 2. Steps

2.1 **Get the names.** Take the members from the command or the pasted note. If a name matches more than one member, ask which one before reading anything.

2.2 **Read the sources** for each member with `get_handover_sources`: chat (including private notes), member record, open Desk tickets. Read **PROBLEMS** first: a source listed there was not read, or only in part. Tell the sender which one, and write "unknown", never "none", for anything it would have shown. If that tool is not available, say so, and ask the sender to paste the chat and any ticket details. Never fill the gap from memory.

2.3 **Work out who the patient is.** The person chatting is often not the patient (a daughter writing for her father, a husband for his wife). Name both.

2.4 **Fill the seven boxes** (section 3) from the sources.

2.5 **Compare the sources** (section 4). Conflicts matter more than gaps.

2.6 **Look for what the sender forgot.** A pasted note is a starting point, not the full list. Check section 5.

2.7 **Ask the sender** (section 6), once, in one message.

2.8 **Write the handover** (section 7) and show it. Change what the sender asks for. Then always ask: "Save this as a private note on the chat?" Text that is only shown or copied is not on record.

2.9 **Save it only after the sender says yes**, with `save_handover`: one private note on each member's chat. Pass the `member_ref`, `people_key` and `chat_id` you were given. If the household has more than one chat, use the one where the case is being discussed, and ask if that is not clear. Leave out the heading: the tool adds it. Then give the sender the finished text it returns, so they can paste it into the Case Coordination WhatsApp group. Only say "saved" if the tool says SAVED or ALREADY SAVED. If the tool is not available or does not confirm, say it is NOT saved, say what the tool said, and give the text to copy. If that text still has "Patient-1" or similar in it, list who each one is by relation and chat ("Patient-1: the member", "Patient-2: her son") and tell the sender to put the real names in **before** pasting it anywhere.

## 3. The seven boxes

Every member gets all seven.

| # | Box | What it must say |
|---|---|---|
| 1 | Situation | One line: who the patient is and what is going on |
| 2 | Next action | What, **who** does it, **by when**. One line per action |
| 3 | Waiting on | Who owes us an answer, and since when |
| 4 | Member was told | The last thing we told or promised them, with date and time |
| 5 | Hospital said | What, from whom, when, and official or unofficial number |
| 6 | Clinical | Red flags, current medicine with name and dose, when it runs out, Dr. Gita's instruction |
| 7 | Tickets and money | Every open Desk ticket (see 3.6), costs agreed or not yet agreed, next bill and when |

3.1 Write **"none"** when you checked and there is nothing. Write **"unknown"** when the sources do not say. These are different. Never use one for the other, and never leave a box out.

3.2 **Never guess.** If a fact has no source, it is unknown. If you worked something out (such as when tablets run out), write "about" and say how.

3.3 Only name the date and time that the source gives. Turn "tomorrow", "Thursday" or "besok" into a date, using the date the message was sent. If it is not clear which day was meant, ask.

3.4 A plan is not a result. "Booked" is not "attended", "sent" is not "received", "asked" is not "answered".

3.5 Clinical content comes from Dr. Gita, a hospital doctor or the record, and you say which. Never add advice of your own.

3.6 **Every ticket gets its own line:** number, what it is for, visit date, created date, status, owner. If the visit date field is empty, use the ticket's subject, description or files. If it is not there either, write "unknown".

3.7 **Do not copy Desk's overdue flag.** A ticket is overdue only if work is still owed and the due date has passed. A ticket that only records a payment is a receipt, never overdue.

## 4. Conflicts

4.1 Compare every **date, time, place, dose, price and person** across the chat, the record, Desk and the sender's note.

4.2 If two sources disagree, show both with where each came from. Do not pick one.

4.3 A conflict on something happening in the next 24 hours goes to the top of the questions.

4.4 A hospital answer from a private number stays marked "unofficial" until an official number confirms it.

## 5. What senders often leave out

Check each of these even if the note does not mention it:

1. Medicine that runs out in the next 7 days, with no refill arranged
2. A follow-up the doctor asked for that nobody booked
3. A question from the member that nobody answered
4. A promise we made with a time that has passed
5. Other people in the family with something open
6. Appointments and deliveries before the receiver's shift ends, or before the office next opens (check weekends and holidays)

If you find something, tell the sender and ask whether it goes in. If it could hurt someone to leave it out (medicine running out, an unchecked red flag), put it in and say why.

## 6. Asking the sender

6.1 Ask only what the sources cannot answer. Never ask for something you already read.

6.2 One message, numbered, short, at most **three questions per member**. Order: conflicts, then who and by when, then the rest.

6.3 Make each question quick to answer: "Who checks he arrived, Faith or Glo?" and not "Please provide more details."

6.4 If the sender does not know or does not answer, write "unknown" and carry on. Never block a handover on a missing answer.

## 7. The handover

7.1 **Language:** the one the sender writes in.

7.2 **Order:** by the time of the next action, earliest first. No priority tags.

7.3 **Length:** short enough to read on a phone. One line per item, no filler, no links. Never drop or merge an action, ticket or red flag to keep it short.

7.4 **Format:** plain text that works in WhatsApp and in a private note. Bold is one asterisk each side.

```
*Handover [sender] ke/to [receiver], [day date, time]*

*1. [Member] (patient: [name, relation])*
Situation: ...
Next: [action], [who], [by when]
Waiting on: ...
Member told: ...
Hospital said: ...
Clinical: ...
Tickets:
- #[number] [what for]: visit [date], created [date], [status], [owner]
Money: ...
```

In Indonesian use: Situasi, Berikutnya, Menunggu, Sudah disampaikan, Kata RS, Klinis, Tiket, Biaya. Write "tidak ada" for none and "belum diketahui" for unknown.

7.5 If you see "Patient-1" or similar in the sources, keep it exactly as written. `save_handover` and `send_shift_summary` put the real names back. Copied text does not get them back: see 2.9. If you were given real names, use them.

## 8. End of shift

Use this when the sender types "/pha-handover end of shift", "selesai shift" or similar.

8.1 Call `list_shift_chats`. It shows chats active this shift, and quiet ones that are still open or snoozed. If the tool is not available, say so and ask the sender which members they worked on and which have something due. Say that quiet chats were not checked.

8.2 Suggest which members need a handover: anything open, promised or waiting, and anything due before the receiver's shift ends, **even if its chat was quiet today**. Show the list in one message with a few words each. Ask the sender what to add or drop, and who receives it.

8.3 Then follow section 2 for the members they confirm. Put all questions in one message, grouped by member, conflicts first.

8.4 Someone who is not a member is handed over the same way. Their `member_ref` starts with `CW-`. Write "not a member, no record" in Situation, and write "unknown" for anything only a record would show. If the sender says they are a member, tell them the record needs that phone number.

8.5 When the handovers are saved, show the email rows: member, one-line situation, next action, who, by when. Earliest first, no links. After the sender says yes, send it once with `send_shift_summary`. It goes to the receiver, with Alex and Dr. Gita copied. Nothing is sent on a timer: if this step is skipped, there is no email. If the tool is not available or does not confirm, say the email was NOT confirmed as sent and give the rows to copy, with the same check for names as in 2.9.

## 9. Emergencies

If the sources show a possible emergency that nobody has acted on (chest pain, stroke signs, severe breathing trouble, uncontrolled bleeding, thoughts of suicide, a limb that is cold, pale and newly painful or weak), stop and tell the sender first, before any questions. A handover is not the way to pass on an emergency: someone has to be called.
