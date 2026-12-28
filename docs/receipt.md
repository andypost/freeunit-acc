# The receipt of a work, fu-receipt/1

A few lines under a finished work: who did it, what changed, whether the internet
was used, what it cost. The page of a newcomer and the yard use the same one.
`play/receipt.py` makes it (`make`) and says it in Russian (`lines`); it needs nothing else.

| Field | Value |
|---|---|
| `format` | `fu-receipt/1` |
| `who`, `kind` | the name of the unit, and `person`, `agent`, `script` or `wasm`; `who` is null for the owner of the town |
| `with` | the other units that worked on it: a list of `who`, `kind`, `model` |
| `what` | one phrase: what was done |
| `at` | when, in seconds; for a merged pull request the time of the merge |
| `changed` | a list of `thing`, `how` (`made`, `changed`, `removed`) and `text`, the words for people |
| `changed_left_out` | how many changes are not in the list |
| `internet`, `internet_to` | `no`, `yes` or `unknown`; the names of the servers, if known |
| `model` | the model; `""` is none, null is unknown |
| `cost` | dollars; 0 is free, null is unknown |
| `told_by` | who says so: `town` when the town did or saw it itself, `unit` when only the unit says so, `github` for GitHub and the signatures of commits |
| `version` | the number of the version of a page, the full SHA of the head of a pull request, or null |
| `back` | the address where the owner can undo it, or null |
| `url` | where the work is, or null |

**Unknown is never "no" and never 0.** `make` takes the internet, the model and the
cost as unknown until somebody says otherwise, and the lines say "неизвестно".

A receipt is a statement, not a proof: it does not change the rights of a unit
and is no reason to merge or to pay.
